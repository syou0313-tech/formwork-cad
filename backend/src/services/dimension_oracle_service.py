"""CAD文字要素の寸法オラクル照合（S7・2026-08-06 実案件教訓の製品化）

実案件（エースベーカリー春日井）で通り芯寸法7箇所の誤読（25〜50mm）を検出できた
唯一の方法＝「CAD原図の文字要素と入力値の機械照合」を、使い捨てスクリプトから
製品機能にする。

役割分担（このソフトの設計原理）:
- 検出 = 機械（このサービス。入力済みスパンがCADの寸法文字に存在するかを突合）
- 判断 = 人間（どちらが図面の正かは人が図面で確かめる。自動修正はしない）
- 再計算 = 幾何（人が直した後の積算実行）

方式の限界（隠さない・プランの弱点宣言そのまま）:
- JWW は図形をパースしない。MFC CArchive の長さ前置き文字列として走査した
  「数値の袋」とのマッチングであり、座標を持たない。
  「その数値がCAD内のどこかにある」ことしか言えず、偽陰性を原理的に排除できない
  （例: 誤読値がたまたま別部材の寸法として実在すると検出できない）
- DXF も TEXT/MTEXT/DIMENSION の文字だけを読む（図形照合はしない）

書き込みは一切しない（ステートレス）。結果の永続化もしない（やらない事項）。
"""
import hashlib
import io
import logging
import re
from collections import Counter
from typing import Optional
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.services.import_sources import import_source_key

logger = logging.getLogger(__name__)

# JWW ファイルの先頭マジック（Jw_cad 独自の MFC バイナリ）
_JWW_MAGIC = b"JwwData"

# 寸法値として扱う範囲（mm）。これ未満/超は部材厚の端数や日付等のノイズと判断
DIM_MIN_MM = 100
DIM_MAX_MM = 200000

# 誤読候補への「近い正値」サジェスト幅（mm）。実案件の誤読は25〜50mmだったが、
# 1:100 図面の読み違いは 100mm 級もあり得るため余裕を持たせる
NEAR_SUGGEST_MM = 200

# cad_only（図面にあるが入力に無い寸法）の下限と件数上限。
# 100/200mm 級は部材厚・かぶり等で大量に出るため、通り芯スパン域に絞る
CAD_ONLY_MIN_MM = 1000
CAD_ONLY_LIMIT = 20

# 全角数字・全角カンマ・全角ピリオドの正規化
_FW_TRANS = str.maketrans("０１２３４５６７８９，．", "0123456789,.")

# 文字列全体が寸法数値（"9,800" / "3700" / "9,800.5"）である判定。
# 部分一致にしない: "W40" や "S-201" の数字を拾うと誤マッチの温床になる。
# CAD の寸法文字は独立した文字要素なので全体一致で十分（実JWWで実証済み）
_NUM_RE = re.compile(r"^(\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?$")


class DimensionOracleService:
    """CAD文字要素と入力済み通り芯スパンの照合（読み取り専用）"""

    # ------------------------------------------------------------------
    # CAD側: 文字要素の抽出
    # ------------------------------------------------------------------

    @staticmethod
    def detect_format(data: bytes, filename: str = "") -> Optional[str]:
        """'jww' | 'dxf' | None。中身のマジック優先・拡張子は補助"""
        if data[:len(_JWW_MAGIC)] == _JWW_MAGIC:
            return "jww"
        lower = (filename or "").lower()
        if lower.endswith(".jww"):
            return "jww"
        if lower.endswith(".dxf"):
            return "dxf"
        # DXF はテキスト形式（先頭付近に SECTION/HEADER が来る）
        head = data[:512]
        if b"SECTION" in head or b"AutoCAD" in head:
            return "dxf"
        return None

    @staticmethod
    def scan_jww_strings(data: bytes, max_len: int = 120) -> list[str]:
        """JWW（MFCバイナリ）から長さ前置き文字列を走査で抽出する。

        MFC CArchive の CString は「長さ1バイト＋cp932本文」で直列化される。
        全バイト位置を長さバイト候補として試し、cp932 で復号でき全文字が
        印字可能なら文字列とみなす。ヒット時はその文字列の直後へ進む
        （"9,800" の内部から "800" を二重に数えない）。
        2026-08-06 実JWW（469KB）で寸法文字の出現回数が手動照合と完全一致。
        """
        out: list[str] = []
        i, length = 0, len(data)
        while i < length:
            n = data[i]
            if 2 <= n <= max_len and i + 1 + n <= length:
                chunk = data[i + 1:i + 1 + n]
                try:
                    s = chunk.decode("cp932")
                except UnicodeDecodeError:
                    i += 1
                    continue
                if s and all(c.isprintable() for c in s):
                    out.append(s)
                    i += 1 + n
                    continue
            i += 1
        return out

    @staticmethod
    def extract_dxf_texts(data: bytes) -> list[str]:
        """DXF から TEXT/MTEXT/DIMENSION の文字だけを抽出する（図形は読まない）。

        import_service.py（取込経路）とは独立: 照合はステートレスな読み取りで、
        取込の座標変換・部材生成の都合を一切持ち込まない。
        """
        import ezdxf
        from ezdxf import recover

        try:
            doc, _auditor = recover.read(io.BytesIO(data))
        except Exception as e:
            raise ValueError(f"DXFの読み取りに失敗しました: {e}")

        out: list[str] = []
        for entity in doc.modelspace():
            try:
                kind = entity.dxftype()
                if kind == "TEXT":
                    out.append(entity.dxf.text or "")
                elif kind == "MTEXT":
                    out.append(entity.plain_text() or "")
                elif kind == "DIMENSION":
                    override = (entity.dxf.get("text", "") or "").strip()
                    if override and override != "<>":
                        out.append(override)
                    else:
                        # 自動計測値（作図単位=mm 前提の構造図）
                        measurement = entity.get_measurement()
                        if isinstance(measurement, (int, float)):
                            out.append(str(int(round(float(measurement)))))
            except Exception:  # 1エンティティの不正で全体を落とさない
                continue
        return [s for s in out if s]

    @staticmethod
    def to_dim_value(s: str) -> Optional[int]:
        """文字列全体が寸法数値なら mm 整数を返す。それ以外は None。

        全角数字を半角へ・前置きの φ/= 等と後置きの mm 単位は剥がす。
        """
        t = s.translate(_FW_TRANS).strip()
        t = t.lstrip("φΦ⌀ø=≒約 ").rstrip()
        for suffix in ("mm", "MM", "㎜"):
            if t.endswith(suffix):
                t = t[: -len(suffix)].rstrip()
        m = _NUM_RE.match(t)
        if not m:
            return None
        v = float(m.group(0).replace(",", ""))
        if not (DIM_MIN_MM <= v <= DIM_MAX_MM):
            return None
        # round() は偶数丸め（9800.5→9800）なので四捨五入に固定する
        return int(v + 0.5)

    @classmethod
    def collect_cad_values(cls, data: bytes, filename: str = "") -> tuple[Counter, dict]:
        """CADファイルから寸法数値の出現回数（mm→回数）と抽出メタを返す"""
        fmt = cls.detect_format(data, filename)
        if fmt == "jww":
            strings = cls.scan_jww_strings(data)
        elif fmt == "dxf":
            strings = cls.extract_dxf_texts(data)
        else:
            raise ValueError(
                "照合できる形式は JWW / DXF のみです。"
                "PDF・画像は文字要素を持たないため照合できません"
                "（Jw_cad なら DXF 保存でも可）")
        values: Counter = Counter()
        for s in strings:
            v = cls.to_dim_value(s)
            if v is not None:
                values[v] += 1
        meta = {
            "format": fmt,
            "text_count": len(strings),
            "dim_token_count": sum(values.values()),
            "dim_value_count": len(values),
        }
        return values, meta

    # ------------------------------------------------------------------
    # 入力側: 照合候補（隣接スパン＋軸全長＋anchors全長）
    # ------------------------------------------------------------------

    @staticmethod
    async def build_entered_candidates(
            db: AsyncSession, project_id: UUID, *, source_key: str | None = None) -> list[dict]:
        """入力済みの通り芯から照合候補を作る。

        候補 = 階×軸ごとの「隣接スパン」＋「両端間の全長」＋ anchors の全長。
        全ペア間距離にしない: 図面に注記されない組合せ（X2-X4 等）まで候補に
        すると「図面に無い」が誤読でなくただの非注記になり、警告が薄まる。
        実案件の誤読7件は全て隣接スパンか全長だった（REPORT 2026-08-06 続き2）。
        階をまたいで同一スパンは1候補に畳む（棟の pit/1F/R階 は同じ通り芯を持つ）。
        """
        # JWW/DXF の文字照合には切り出し位置の情報がない。部分図は取込時の配置と照合する。
        anchor_rows = (await db.execute(text("""
            SELECT a.type, a.length, f.name, a.source_key
            FROM anchors a LEFT JOIN floors f ON f.id = a.floor_id AND f.project_id = a.project_id
            WHERE a.project_id = :pid AND NOT a.is_partial
              AND (CAST(:source AS text) IS NULL OR a.source_key IS NULL OR a.source_key = :source)
            ORDER BY f.name, a.type, a.length
        """), {"pid": project_id, "source": source_key})).all()
        # 対象図面の取込先が分かるときは、その階の通り芯を使う。旧案件は全階の従来照合を保つ。
        source_floors = {row.name for row in anchor_rows if source_key and row.source_key and row.name}
        rows = (await db.execute(text("""
            SELECT f.name, g.axis_type, g.label, g.coordinate
            FROM grids g JOIN floors f ON g.floor_id = f.id
            WHERE f.project_id = :pid
            ORDER BY f.name, g.axis_type, g.coordinate, g.label
        """), {"pid": str(project_id)})).all()

        by_group: dict[tuple[str, str], list[tuple[str, float]]] = {}
        for floor_name, axis, label, coord in rows:
            if source_floors and floor_name not in source_floors:
                continue
            by_group.setdefault((floor_name, axis), []).append(
                (label, float(coord)))

        # (axis, from, to, value_mm) -> {floors, kind}
        merged: dict[tuple, dict] = {}

        def add(axis: str, from_label: str, to_label: str,
                value_mm: int, floor_name: str, kind: str) -> None:
            if value_mm <= 0:
                return
            key = (axis, from_label, to_label, value_mm)
            entry = merged.setdefault(
                key, {"axis": axis, "from_label": from_label,
                      "to_label": to_label, "value_mm": value_mm,
                      "floors": [], "kind": kind})
            if floor_name not in entry["floors"]:
                entry["floors"].append(floor_name)

        for (floor_name, axis), grid_list in by_group.items():
            if len(grid_list) < 2:
                continue
            ordered = sorted(grid_list, key=lambda t: t[1])
            for (l1, c1), (l2, c2) in zip(ordered, ordered[1:]):
                add(axis, l1, l2, int(round((c2 - c1) * 1000.0)),
                    floor_name, "adjacent")
            if len(ordered) >= 3:  # 2本なら全長=隣接スパンで重複
                first, last = ordered[0], ordered[-1]
                add(axis, first[0], last[0],
                    int(round((last[1] - first[1]) * 1000.0)),
                    floor_name, "total")

        for anchor_type, anchor_len, floor_name, _source in anchor_rows:
            if anchor_len is None:
                continue
            upper = (anchor_type or "").upper()
            axis = "X" if "WIDTH" in upper else ("Y" if "DEPTH" in upper else None)
            if axis is None:
                continue
            add(axis, "全長", f"申告値({anchor_type})",
                int(round(float(anchor_len) * 1000.0)), floor_name or "-", "anchor")

        return list(merged.values())

    # ------------------------------------------------------------------
    # 照合
    # ------------------------------------------------------------------

    @classmethod
    async def check(cls, db: AsyncSession, project_id: UUID,
                    data: bytes, filename: str = "", *, drawing_id: UUID | None = None) -> dict:
        """入力済みスパンとCAD寸法文字を突合し、誤読候補を返す（書き込みなし）"""
        cad_values, meta = cls.collect_cad_values(data, filename)
        # JWW/DXF は 1 頁。保管図面は ID、直接渡された図面は原本ハッシュで対応させる。
        source_key = import_source_key(drawing_id, 1, hashlib.sha256(data).hexdigest())
        candidates = await cls.build_entered_candidates(db, project_id, source_key=source_key)

        matched: list[dict] = []
        not_in_cad: list[dict] = []
        matched_value_set: set[int] = set()

        for cand in sorted(candidates,
                           key=lambda c: (c["axis"], c["value_mm"])):
            occurrences = cad_values.get(cand["value_mm"], 0)
            row = {**cand, "occurrences": occurrences}
            if occurrences > 0:
                matched.append(row)
                matched_value_set.add(cand["value_mm"])
            else:
                nearest = sorted(
                    ({"value_mm": v, "occurrences": n,
                      "diff_mm": v - cand["value_mm"]}
                     for v, n in cad_values.items()
                     if abs(v - cand["value_mm"]) <= NEAR_SUGGEST_MM),
                    key=lambda x: (abs(x["diff_mm"]), -x["occurrences"]))
                row["nearest"] = nearest[:3]
                not_in_cad.append(row)

        cad_only = sorted(
            ({"value_mm": v, "occurrences": n}
             for v, n in cad_values.items()
             if v >= CAD_ONLY_MIN_MM and n >= 2
             and v not in matched_value_set),
            key=lambda x: (-x["occurrences"], x["value_mm"]))[:CAD_ONLY_LIMIT]

        return {
            "meta": meta,
            "candidate_count": len(candidates),
            "matched": matched,
            "entered_not_in_cad": not_in_cad,
            "cad_only_candidates": cad_only,
            # 方式の限界を結果にも明記（UIがそのまま表示できる文で）
            "caveat": (
                "この照合は図面の寸法文字と数値で突き合わせるだけで、位置は見ていません。"
                "「図面に無い」は誤読の有力候補ですが、"
                "「図面にある」は正しさの保証ではありません（別の寸法と偶然一致し得ます）。"
                "最終判断は図面を見て人が行ってください"),
        }
