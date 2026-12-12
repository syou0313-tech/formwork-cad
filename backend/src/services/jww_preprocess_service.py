"""Jw_cad（JWW）原本の検証とAI向け画像化。

利用者には .jww をそのままアップロードしてもらい、サーバー内部だけで
ベクトル／文字要素をPNGへ描画する。PDFやDXFへの事前書き出しは要求しない。

ezjww は現在パス入力APIのため、アップロードバイトを推測不能な一時名へ書き、
処理後に必ず削除する。原本のファイル名や内容を恒久的な変換ファイルへ複製しない。
"""
from __future__ import annotations

import io
import logging
import math
import os
import re
import tempfile
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from PIL import Image, ImageDraw, ImageFont

from src.core.exceptions import ServiceUnavailableError
from src.services.jww_expansion_gate import expansion_slot
from src.services.jww_regions import (
    clip_path,
    draw_large_circle,
    enclosing_bounds,
    mask_regions,
    normalize_regions,
    render_layout,
    suggest_region,
)

logger = logging.getLogger(__name__)

JWW_MAGIC = b"JwwData."
JWW_MIME = "application/x-jww"

# 実案件（約23万展開要素）に十分な余裕を持たせつつ、ブロック展開による
# 異常なメモリ消費を無制限に許さない。
# 展開後の図形の数の上限。実図面の最大184万件（約3GB・15秒）の約1.6倍（2026-12-11 に100万から上げた）
MAX_JWW_RENDER_ENTITIES = 3_000_000
MAX_JWW_BYTES = 64 * 1024 * 1024
MAX_BLOCK_NESTING = 32

# Geminiへ渡す既定サイズ。A1/A0級の寸法文字を残しながら、8K全体図で
# 実測したAIタイムアウトと画像メモリ増大を抑える。
DEFAULT_JWW_LONG_SIDE = 4096
MIN_JWW_LONG_SIDE = 512
MAX_JWW_LONG_SIDE = 8192
# 大判JWWだけを高解像度で一度描画し、そのPNGを後段でタイル分割する。
# 初期導入は実測済み約23万要素を含み、通常図面へ波及しない境界に固定する。
TILED_JWW_ENTITY_THRESHOLD = 200_000
TILED_JWW_LONG_SIDE = 8192

# SOLID（JWW のソリッド＝塗りつぶし。円形ソリッドの展開も含む）と FILLED_POLYGON は、
# 構造図の柱・壁の断面の塗りで普通に使われる。描けないと取込そのものが止まるので、
# 薄い灰色で塗り、線と文字はその上に描く（塗りで線や符号を隠さない）。
_SUPPORTED_RENDER_TYPES = frozenset({"LINE", "POINT", "TEXT", "CIRCLE", "ELLIPSE", "SOLID", "FILLED_POLYGON"})
_FILL_COLOR = (170, 170, 170)


def _segments_cross(a: tuple[float, float], b: tuple[float, float],
                    c: tuple[float, float], d: tuple[float, float]) -> bool:
    def side(p, q, r) -> float:
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    return (side(a, b, c) * side(a, b, d) < 0) and (side(c, d, a) * side(c, d, b) < 0)


def _solid_outline(entity: dict[str, Any]) -> list[tuple[float, float]]:
    """SOLID の 4 点を、辺が交差しない順（蝶ネクタイにならない順）に並べる（ezjww の plot と同じ考え方）。"""
    points = [
        (_number(entity.get(f"x{i}"), field="ソリッドX座標"), _number(entity.get(f"y{i}"), field="ソリッドY座標"))
        for i in (1, 2, 3, 4)
    ]
    if _segments_cross(points[0], points[1], points[2], points[3]) or _segments_cross(
            points[1], points[2], points[3], points[0]):
        cx = sum(p[0] for p in points) / 4
        cy = sum(p[1] for p in points) / 4
        points = sorted(points, key=lambda p: math.atan2(p[1] - cy, p[0] - cx))
    return points


def _filled_polygon_outline(entity: dict[str, Any]) -> list[tuple[float, float]]:
    points = [
        (_number(p.get("x"), field="塗り多角形X座標"), _number(p.get("y"), field="塗り多角形Y座標"))
        for p in (entity.get("points") or []) if isinstance(p, dict)
    ]
    if len(points) < 3:
        raise ValueError("JWWの塗りつぶしの頂点が足りません")
    return points

# ezjww 0.2.12 の explode_inserts=True は、一部のJWW原始要素を複数の
# DXF要素へ変換する。特に円弧は最大96線、楕円弧は最大256線、円形ソリッド
# のリングは最大128面になる。ブロック参照数だけを数えると、その倍率分だけ
# 展開量を過小評価するため、公式変換実装の上限を安全側に丸めて使う。
_PRIMITIVE_EXPANSION_UPPER_BOUNDS = {
    "LINE": 1,
    "POINT": 1,
    "TEXT": 1,
    "SOLID": 1,
    "DIMENSION": 2,
    "CIRCLE_SOLID": 128,
}
_FONT_CANDIDATES = (
    # Docker（backend/Dockerfile の fonts-noto-cjk）
    Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
    Path("/usr/share/fonts/opentype/noto/NotoSansCJKjp-Regular.otf"),
    # 一般的なLinux環境
    Path("/usr/share/fonts/opentype/ipafont-gothic/ipag.ttf"),
    # WSLでのローカル検証
    Path("/home/syou/.local/share/fonts/notosans/NotoSansJP-Regular.otf"),
    Path("/mnt/c/Windows/Fonts/msgothic.ttc"),
    # 最終フォールバック（日本語グリフは持たない）
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
)


def _number(value: Any, *, field: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"JWWの{field}が数値ではありません") from exc
    if not math.isfinite(result):
        raise ValueError(f"JWWの{field}が有限値ではありません")
    return result


def _block_number(value: Any, *, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"JWWの{field}が不正です")
    return value


_LAYER_NAME_FIELD = re.compile(r"header\.layer_groups\[\d+\](\.layers\[\d+\])?\.name")


_BLOCK_TIME_MARKER = b"\x0a\x00\x00\x80"
_BLOCK_TIME_MIN = 315_532_800      # 1980-01-01
_BLOCK_TIME_MAX = 4_102_444_800    # 2100-01-01


def _normalize_block_definition_times(data: bytes) -> tuple[bytes, int]:
    """ブロック定義の「目印 0x8000000A ＋ 8バイトの時刻」を4バイトの時刻へ直す。

    他のCADから変換した JWW は、ブロック定義（CDataList）の時刻をこの形で書く。
    ezjww 0.2.12（0.7.15 も同じ）は4バイトの時刻と読み、後ろの名前の長さから読み違えて
    ブロック参照を解決できなかった（実図面35件・2026-12-11。8バイトの時刻は作図日と一致）。
    次の全部を満たす所だけ直す: 直前の「参照あり」の欄が0か1、時刻の上位4バイトが0、
    時刻が1980〜2100年、直後の名前の長さが1バイトで収まり名前にNULが無い。
    直した数を返す。使うかどうかは読み直した結果で決める（``_open_drawing``）。
    """
    out = bytearray()
    last = 0
    count = 0
    index = data.find(_BLOCK_TIME_MARKER)
    while index >= 0:
        name_at = index + 12
        accepted = False
        if index >= 4 and name_at < len(data) and data[index + 8:name_at] == b"\0\0\0\0":
            when = int.from_bytes(data[index + 4:index + 8], "little")
            referenced = int.from_bytes(data[index - 4:index], "little")
            length = data[name_at]
            name = data[name_at + 1:name_at + 1 + length]
            accepted = (
                _BLOCK_TIME_MIN <= when <= _BLOCK_TIME_MAX
                and referenced in (0, 1)
                and length < 0xFF
                and len(name) == length
                and b"\0" not in name
            )
        if accepted:
            out += data[last:index] + data[index + 4:index + 8]
            last = name_at
            count += 1
            index = data.find(_BLOCK_TIME_MARKER, name_at)
        else:
            index = data.find(_BLOCK_TIME_MARKER, index + 1)
    out += data[last:]
    return bytes(out), count


def _document_of(drawing: Any) -> dict[str, Any]:
    document = getattr(drawing, "jww_document", None)
    return document if isinstance(document, dict) else {}


def _has_unresolved_blocks(drawing: Any) -> bool:
    validation = _document_of(drawing).get("validation")
    return bool(isinstance(validation, dict) and validation.get("has_unresolved"))


def _diagnostic_codes(drawing: Any) -> set[str]:
    return {
        str(item.get("code"))
        for item in _document_of(drawing).get("diagnostics") or []
        if isinstance(item, dict)
    }


def _tolerable_layer_name_decode_fields(audit: dict[str, Any]) -> list[str] | None:
    """解析の警告が「画層・画層グループの名前の文字化け」だけなら、その箇所を返す。

    実図面3件が、画層の名前1か所の1文字を CP932 で読めないだけで取込ごと止まった
    （2026-12-11）。画層の名前は描画にも部材の読取にも使わず、図形は欠けていない。
    図形の文字・ブロックの名前の文字化けや、ほかの種類の警告が混じる時は None
    （今までどおり止める）。
    """
    if not audit.get("has_issues"):
        return None
    if list(audit.get("issue_codes") or []) != ["CP932_DECODE_REPLACED"]:
        return None
    fields = [str(v) for v in audit.get("decode_affected_fields") or []]
    if not fields or not all(_LAYER_NAME_FIELD.fullmatch(f) for f in fields):
        return None
    return fields


_ARC_START_ANGLE_LIMIT = 1_000.0


def _arc_expansion_upper_bound(entity: dict[str, Any]) -> int:
    """円弧1つが ezjww 0.2.12 で何本の線になるかの上限を、円弧の角度から出す。

    ezjww（crates/ezjww-core/src/dxf.rs）は、真円弧を ceil(角度/360°×96) 本（8〜192）、
    楕円弧を ceil(角度/2π×128) 本（12〜256）の線に分ける。全周の楕円は128本。
    角度に関係なく最大（96・256）と数えていた時は、ブロックの無い実図面（円弧 約1.9万個）
    が見積もり180万件超で止まった（実際の展開は51.7万件・2026-12-11）。
    丸めの揺れに1本の余裕を足す。角度がごく小さい時は、正規化で全周に回り込み得るので最大を使う。
    角度を読めない時も最大に倒す。
    """
    true_arc = entity.get("flatness") == 1.0
    full_max = 96 if true_arc else 128
    hard_max = 96 if true_arc else 256
    try:
        angle = abs(float(entity.get("arc_angle")))
    except (TypeError, ValueError):
        return hard_max
    if not math.isfinite(angle):
        return hard_max
    # 始まりの角度が桁外れに大きいと、ezjww の中で start+角度 が start に丸められ全周扱いになる。
    # 実図面の値は ±2π の内側なので、その外は細工・破損として最大に倒す（2026-12-11 点検）
    try:
        start = float(entity.get("start_angle"))
    except (TypeError, ValueError):
        return hard_max
    if not math.isfinite(start) or abs(start) > _ARC_START_ANGLE_LIMIT:
        return hard_max
    if not true_arc and entity.get("is_full_circle"):
        return full_max
    if angle < 1e-6:
        return full_max
    if angle >= 2 * math.pi - 1e-6:
        # 真円弧は ezjww が度で正規化するので全周が上限。楕円弧は角度のまま分けるので、
        # 全周を超える角度は 256 まで増える（2026-12-11 点検）
        if true_arc:
            return full_max
        return min(max(math.ceil(angle / (2 * math.pi) * 128) + 1, full_max), hard_max)
    per_turn, minimum = (96, 8) if true_arc else (128, 12)
    return min(max(math.ceil(angle / (2 * math.pi) * per_turn) + 1, minimum), hard_max)


def _ellipse_points(entity: dict[str, Any]) -> list[tuple[float, float]]:
    """ezjww の ELLIPSE を折れ線の点にする（ezjww の楕円弧と同じ分割: ceil(角度/2π×128)・12〜256）。

    ブロックの中の円を縦横で違う倍率で置くと ELLIPSE になる。値を読めない時は止める。
    """
    cx = _number(entity.get("center_x"), field="楕円中心X座標")
    cy = _number(entity.get("center_y"), field="楕円中心Y座標")
    major_x = _number(entity.get("major_axis_x"), field="楕円長軸X")
    major_y = _number(entity.get("major_axis_y"), field="楕円長軸Y")
    ratio = _number(entity.get("minor_ratio"), field="楕円短軸比")
    start = _number(entity.get("start_param"), field="楕円開始角")
    end = _number(entity.get("end_param"), field="楕円終了角")
    if end <= start:
        end += 2 * math.pi
    segments = min(max(math.ceil((end - start) / (2 * math.pi) * 128), 12), 256)
    minor_x, minor_y = -major_y * ratio, major_x * ratio
    points = []
    for index in range(segments + 1):
        t = start + (end - start) * index / segments
        c, s_ = math.cos(t), math.sin(t)
        points.append((cx + major_x * c + minor_x * s_, cy + major_y * c + minor_y * s_))
    return points


def _primitive_expansion_upper_bound(entity: dict[str, Any]) -> int:
    """ezjww 0.2.12 が1原始要素から作るDXF要素数の安全側上限。"""
    kind = str(entity.get("type") or "").upper()
    if kind == "ARC":
        return _arc_expansion_upper_bound(entity)
    if kind == "CIRCLE":
        # 真円は1要素のまま。楕円は最大128線だが、将来差分にも安全な256で拘束する。
        return 1 if entity.get("flatness") == 1.0 else 256
    try:
        return _PRIMITIVE_EXPANSION_UPPER_BOUNDS[kind]
    except KeyError as exc:
        raise ValueError(
            f"JWWの未展開要素種別を安全に評価できません（{kind or '種別不明'}）"
        ) from exc


def _read_jww(path: str) -> Any:
    """依存をJWW利用時だけ読み込む。

    依存導入前の開発コンテナへソースが先にマウントされても、PDF/画像など
    既存機能全体をimport errorで停止させない。正式イメージにはrequirementsで導入する。
    """
    try:
        from ezjww import readfile

        # パーサーが遅延importする依存の欠落も、入力破損とは区別する。
        return readfile(path)
    except ImportError as exc:
        logger.error("JWW解析依存 ezjww を読み込めません: %s", exc)
        raise ServiceUnavailableError(
            message=(
                "JWW解析機能を現在利用できません。"
                "入力ファイルの問題ではないため、サーバー管理者に連絡してください"
            ),
            details={"feature": "jww_import", "dependency": "ezjww"},
        ) from exc


class JwwPreprocessService:
    """JWWの実体検証・単一図面PNGレンダリング。"""

    @staticmethod
    def is_jww(data: bytes) -> bool:
        return data[: len(JWW_MAGIC)] == JWW_MAGIC

    @staticmethod
    def _read_path(path: str) -> Any:
        try:
            return _read_jww(path)
        except ServiceUnavailableError:
            # サーバー依存の欠落を顧客ファイルの破損へすり替えない。
            raise
        except Exception as exc:
            raise ValueError(
                "JWWを読み取れませんでした（破損または未対応バージョンの可能性）"
            ) from exc

    @staticmethod
    @contextmanager
    def _open_drawing(data: bytes) -> Iterator[tuple[Any, int]]:
        if not JwwPreprocessService.is_jww(data):
            raise ValueError("JWWファイルの実体を確認できません")
        if len(data) > MAX_JWW_BYTES:
            raise ValueError(
                "JWWファイルが大きすぎます"
                f"（上限{MAX_JWW_BYTES // (1024 * 1024)}MB）"
            )

        path: str | None = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".jww", delete=False) as temporary:
                path = temporary.name
                # delete=False の一時ファイルは、write が途中で失敗しても自動削除
                # されない。先に path を退避し、finally が部分書込みも必ず消せる
                # 状態にしてから原本を書き込む。
                temporary.write(data)
            drawing = JwwPreprocessService._read_path(path)
            corrections = 0
            if _has_unresolved_blocks(drawing):
                fixed, count = _normalize_block_definition_times(data)
                if count:
                    with open(path, "wb") as rewritten:
                        rewritten.write(fixed)
                    try:
                        candidate = JwwPreprocessService._read_path(path)
                    except ValueError:
                        # 直した版を読めない時も、元の中身で読み直して元の理由で止める（2026-12-11 点検）
                        candidate = None
                    defs = _document_of(candidate).get("block_defs") if candidate is not None else None
                    if (
                        candidate is not None
                        and not _has_unresolved_blocks(candidate)
                        and isinstance(defs, list) and len(defs) == count
                        and _diagnostic_codes(candidate) <= _diagnostic_codes(drawing)
                    ):
                        drawing, corrections = candidate, count
                    else:
                        # 直した版は捨て、元の中身で読み直して今までどおりに扱う
                        with open(path, "wb") as restored:
                            restored.write(data)
                        drawing = JwwPreprocessService._read_path(path)
            yield drawing, corrections
        finally:
            if path:
                try:
                    os.unlink(path)
                except OSError:
                    logger.warning("JWW解析用一時ファイルを削除できませんでした: %s", path)

    @staticmethod
    def _preflight_expansion(drawing: Any) -> dict[str, int]:
        """ブロックを展開せず、展開後要素数の安全側上限を計算する。

        ezjwwの ``to_dxf(explode_inserts=True)`` は結果リストを一括生成するため、
        展開後の件数検査だけでは高ファンアウトの入れ子ブロックを防げない。
        未展開の ``jww_document`` を有向グラフとして検査し、上限・循環・深さを
        変換前に確定する。費用は定義ごとにメモ化し、乗算は上限+1で飽和させる。
        """
        try:
            document = drawing.jww_document
        except (AttributeError, ImportError) as exc:
            raise ServiceUnavailableError(
                message=(
                    "JWW解析機能を現在利用できません。"
                    "入力ファイルの問題ではないため、サーバー管理者に連絡してください"
                ),
                details={"feature": "jww_import", "stage": "expansion_preflight"},
            ) from exc

        if not isinstance(document, dict):
            raise ServiceUnavailableError(
                message=(
                    "JWW解析機能を現在利用できません。"
                    "入力ファイルの問題ではないため、サーバー管理者に連絡してください"
                ),
                details={"feature": "jww_import", "stage": "expansion_preflight"},
            )

        root_entities = document.get("entities")
        raw_block_defs = document.get("block_defs")
        if not isinstance(root_entities, list) or not isinstance(raw_block_defs, list):
            raise ValueError("JWWの未展開図形構造を検査できません")

        block_defs: dict[int, list[Any]] = {}
        raw_entity_count = len(root_entities)
        for index, block_def in enumerate(raw_block_defs):
            if not isinstance(block_def, dict):
                raise ValueError("JWWのブロック定義を検査できません")
            number = _block_number(
                block_def.get("number"),
                field=f"ブロック定義番号（{index + 1}件目）",
            )
            entities = block_def.get("entities")
            if not isinstance(entities, list):
                raise ValueError(f"JWWのブロック定義{number}を検査できません")
            # ezjww 0.2.12 と同じく、重複番号は後の定義を採用する。
            block_defs[number] = entities
            raw_entity_count += len(entities)

        limit = MAX_JWW_RENDER_ENTITIES
        memo: dict[int, tuple[int, int]] = {}
        visiting: list[int] = []

        def capped_add(total: int, value: int, multiplier: int = 1) -> int:
            if total > limit or value > limit:
                return limit + 1
            if value and multiplier > (limit - total) // value:
                return limit + 1
            return total + value * multiplier

        def block_metrics(number: int) -> tuple[int, int]:
            cached = memo.get(number)
            if cached is not None:
                if len(visiting) + cached[1] > MAX_BLOCK_NESTING:
                    raise ValueError(
                        "JWWのブロック階層が深すぎます"
                        f"（上限{MAX_BLOCK_NESTING}階層）"
                    )
                return cached
            if number in visiting:
                cycle_start = visiting.index(number)
                cycle = visiting[cycle_start:] + [number]
                raise ValueError(
                    "JWWのブロック定義に循環参照があります（"
                    + " → ".join(map(str, cycle))
                    + "）"
                )
            if len(visiting) >= MAX_BLOCK_NESTING:
                raise ValueError(
                    "JWWのブロック階層が深すぎます"
                    f"（上限{MAX_BLOCK_NESTING}階層）"
                )
            try:
                entities = block_defs[number]
            except KeyError as exc:
                raise ValueError(
                    f"JWWのブロック参照を解決できません（定義番号{number}）"
                ) from exc

            visiting.append(number)
            try:
                budget, nested_depth = entity_metrics(entities)
            finally:
                visiting.pop()
            result = (budget, nested_depth + 1)
            memo[number] = result
            return result

        def entity_metrics(entities: list[Any]) -> tuple[int, int]:
            budget = 0
            child_counts: Counter[int] = Counter()
            for entity in entities:
                if not isinstance(entity, dict):
                    raise ValueError("JWWの未展開図形要素を検査できません")
                kind = str(entity.get("type") or "").upper()
                if kind == "BLOCK":
                    number = _block_number(
                        entity.get("def_number"), field="ブロック参照番号"
                    )
                    child_counts[number] += 1
                else:
                    budget = capped_add(
                        budget, _primitive_expansion_upper_bound(entity)
                    )

            max_depth = 0
            for number, occurrences in child_counts.items():
                child_budget, child_depth = block_metrics(number)
                budget = capped_add(budget, child_budget, occurrences)
                max_depth = max(max_depth, child_depth)
            return budget, max_depth

        expansion_budget, max_depth = entity_metrics(root_entities)
        if expansion_budget > limit:
            raise ValueError(
                "JWWのブロック展開前見積要素数が多すぎます"
                f"（{limit:,}件超・上限{limit:,}件）"
            )
        return {
            "source_entity_count": len(root_entities),
            "raw_entity_count": raw_entity_count,
            "reachable_block_definition_count": len(memo),
            "expansion_entity_upper_bound": expansion_budget,
            "block_nesting_depth": max_depth,
        }

    @staticmethod
    def _render_data(
        drawing: Any, version: int | None = None,
    ) -> tuple[list[dict[str, Any]], dict[str, float], dict[str, Any]]:
        preflight = JwwPreprocessService._preflight_expansion(drawing)
        try:
            converted = drawing.to_dxf(
                explode_inserts=True,
                max_block_nesting=MAX_BLOCK_NESTING,
            )
            audit = drawing.audit(
                explode_inserts=True,
                max_block_nesting=MAX_BLOCK_NESTING,
            )
            bounds = drawing.bbox(
                explode_inserts=True,
                max_block_nesting=MAX_BLOCK_NESTING,
            )
        except ImportError as exc:
            # readfile後に変換器が遅延importする依存も、原本破損ではなく
            # サーバー構成エラーとして503へ分類する。
            logger.error("JWW図形展開の実行時依存を読み込めません: %s", exc)
            raise ServiceUnavailableError(
                message=(
                    "JWW解析機能を現在利用できません。"
                    "入力ファイルの問題ではないため、サーバー管理者に連絡してください"
                ),
                details={"feature": "jww_import", "stage": "entity_expansion"},
            ) from exc
        except Exception as exc:
            raise ValueError("JWWの図形要素を展開できませんでした") from exc

        tolerated_decode_fields = _tolerable_layer_name_decode_fields(audit)
        if audit.get("has_issues") and tolerated_decode_fields is None:
            issue_codes = ", ".join(str(v) for v in audit.get("issue_codes") or [])
            detail = (audit.get("warnings") or ["解析警告あり"])[0]
            raise ValueError(
                "JWWを欠落なく解釈できませんでした"
                f"（{issue_codes or '詳細不明'}: {str(detail)[:180]}）"
            )

        entities = list(converted.get("entities") or [])
        if not entities:
            if version == 420:
                raise ValueError(
                    "JWW 4.20から表示できる図形要素を読み取れませんでした。"
                    "原本をJw_cadで開いて図形を確認し、新しい形式で別名保存するか、"
                    "PDFに書き出して取り込んでください。"
                )
            raise ValueError("JWWに表示できる図形要素がありません")
        if len(entities) > MAX_JWW_RENDER_ENTITIES:
            raise ValueError(
                "JWWの展開後要素数が多すぎます"
                f"（{len(entities):,}件・上限{MAX_JWW_RENDER_ENTITIES:,}件）"
            )

        type_counts = Counter(str(entity.get("type") or "") for entity in entities)
        unsupported = sorted(set(type_counts) - _SUPPORTED_RENDER_TYPES)
        if unsupported:
            raise ValueError(
                "JWWに現在描画できない要素があります（"
                + ", ".join(unsupported)
                + "）"
            )

        if not bounds:
            raise ValueError("JWWの描画範囲を取得できません")
        normalized_bounds = {
            "min_x": _number(bounds.get("min_x"), field="最小X座標"),
            "min_y": _number(bounds.get("min_y"), field="最小Y座標"),
            "max_x": _number(bounds.get("max_x"), field="最大X座標"),
            "max_y": _number(bounds.get("max_y"), field="最大Y座標"),
            "width": _number(bounds.get("width"), field="図面幅"),
            "height": _number(bounds.get("height"), field="図面高さ"),
        }
        if normalized_bounds["width"] <= 0 or normalized_bounds["height"] <= 0:
            raise ValueError("JWWの描画範囲が空です")

        meta = {
            "entity_count": len(entities),
            "entity_types": dict(sorted(type_counts.items())),
            "audit_issue_codes": list(audit.get("issue_codes") or []),
            # 画層の名前だけの文字化けは止めずに通し、化けた箇所をここに残す（黙って捨てない）
            "tolerated_decode_fields": tolerated_decode_fields or [],
            "bbox": normalized_bounds,
            **preflight,
        }
        return entities, normalized_bounds, meta

    @staticmethod
    @expansion_slot()
    def validate(data: bytes) -> dict[str, Any]:
        """原本を最後まで展開し、欠落警告・空図面・異常要素数を検査する。"""
        with JwwPreprocessService._open_drawing(data) as (drawing, corrections):
            version = int.from_bytes(data[8:12], "little")
            _entities, _bounds, meta = JwwPreprocessService._render_data(drawing, version)
        meta["block_time_corrections"] = corrections
        return meta

    @staticmethod
    @expansion_slot()
    def review_text(data: bytes) -> tuple[list[tuple], dict]:
        """読取確認用に、描画した文字と挿入位置だけを取り出す。図形の展開上限と同時実行制限は描画と共通。"""
        with JwwPreprocessService._open_drawing(data) as (drawing, _):
            version = int.from_bytes(data[8:12], "little")
            entities, bounds, _ = JwwPreprocessService._render_data(drawing, version)
        texts = []
        chars = 0
        for entity in entities:
            if entity["type"] != "TEXT":
                continue
            text = str(entity.get("content") or "").strip()
            if not text:
                continue
            # 上限で打ち切った一覧を「照合済み」にしない。
            chars += len(text)
            if len(texts) >= 20000 or chars > 1_000_000:
                raise ValueError("文字数が多いため符号を照合できません")
            texts.append((text, _number(entity.get("x"), field="文字のX座標"),
                          _number(entity.get("y"), field="文字のY座標"),
                          abs(_number(entity.get("height") or 2.5, field="文字高さ"))))
        return texts, bounds

    @staticmethod
    def _font_path() -> Path | None:
        return next((path for path in _FONT_CANDIDATES if path.exists()), None)

    @staticmethod
    def _select_render_long_side(
        meta: dict[str, Any],
        *,
        requested_long_side: int,
        enable_large_jww_tiling: bool,
    ) -> tuple[int, bool]:
        """展開後の実件数だけで描画サイズとタイル経路を決める。"""

        use_tiled_extraction = bool(
            enable_large_jww_tiling
            and meta.get("entity_count", 0) >= TILED_JWW_ENTITY_THRESHOLD
        )
        return (
            TILED_JWW_LONG_SIDE if use_tiled_extraction else requested_long_side,
            use_tiled_extraction,
        )

    @staticmethod
    @expansion_slot()
    def render_png(
        data: bytes,
        *,
        long_side: int = DEFAULT_JWW_LONG_SIDE,
        enable_large_jww_tiling: bool = False,
        jww_regions: list[dict[str, float]] | None = None,
    ) -> tuple[bytes, dict[str, Any]]:
        """元の図形から全体または指定矩形の和集合を描き、座標変換に使う情報も返す。"""
        long_side = int(long_side)
        if long_side < MIN_JWW_LONG_SIDE or long_side > MAX_JWW_LONG_SIDE:
            raise ValueError(
                f"JWW描画サイズは{MIN_JWW_LONG_SIDE}〜{MAX_JWW_LONG_SIDE}pxで指定してください"
            )

        with JwwPreprocessService._open_drawing(data) as (drawing, corrections):
            version = int.from_bytes(data[8:12], "little")
            entities, original, meta = JwwPreprocessService._render_data(drawing, version)
        # ブロック定義の時刻を直して読んだ数（0なら直していない）。黙って直さない
        meta["block_time_corrections"] = corrections

        # 判定のためにvalidate/_render_dataをもう一度呼ばない。展開済み実件数を
        # そのまま使い、同じ entities を選択した解像度で一度だけ描画する。
        long_side, use_tiled_extraction = JwwPreprocessService._select_render_long_side(
            meta,
            requested_long_side=long_side,
            enable_large_jww_tiling=enable_large_jww_tiling,
        )

        regions = normalize_regions(jww_regions, original)
        bounds = enclosing_bounds(regions) if regions else original
        suggestion = suggest_region(entities, original)
        warning = None
        if not regions and suggestion:
            warning = (
                "図面から離れた図形があり、全体表示では本体が小さくなります。"
                "取込範囲の候補を確認するか、範囲を選択してください。"
            )
        canvas_width, canvas_height, margin, scale = render_layout(bounds, long_side)
        min_x = bounds["min_x"]
        max_y = bounds["max_y"]

        def point(x_value: Any, y_value: Any) -> tuple[int, int]:
            x = _number(x_value, field="X座標")
            y = _number(y_value, field="Y座標")
            try:
                return (
                    round(margin + (x - min_x) * scale),
                    round(margin + (max_y - y) * scale),
                )
            except OverflowError as exc:
                raise ValueError("JWWの選択範囲を広げてください") from exc

        image = Image.new("RGB", (canvas_width, canvas_height), "white")
        draw = ImageDraw.Draw(image)
        text_entities: list[dict[str, Any]] = []
        ink = (24, 24, 24)

        def line(start, end):
            segment = clip_path([start, end], image.size) if regions else [start, end]
            if segment:
                draw.line(segment, fill=ink, width=1)

        # 塗りを先に描き、線・円・文字を上に重ねる
        for entity in entities:
            kind = entity.get("type")
            if kind == "SOLID":
                outline = _solid_outline(entity)
            elif kind == "FILLED_POLYGON":
                outline = _filled_polygon_outline(entity)
            else:
                continue
            polygon = [point(x, y) for x, y in outline]
            if regions:
                polygon = clip_path(polygon, image.size)
            if len(polygon) >= 3:
                draw.polygon(polygon, fill=_FILL_COLOR, outline=_FILL_COLOR)

        for entity in entities:
            kind = entity.get("type")
            if kind == "LINE":
                line(
                    point(entity.get("x1"), entity.get("y1")),
                    point(entity.get("x2"), entity.get("y2")),
                )
            elif kind == "POINT":
                x, y = point(entity.get("x"), entity.get("y"))
                if 0 <= x < canvas_width and 0 <= y < canvas_height:
                    draw.point((x, y), fill=ink)
            elif kind == "ELLIPSE":
                curve = [point(x, y) for x, y in _ellipse_points(entity)]
                for start, end in zip(curve, curve[1:]):
                    line(start, end)
            elif kind == "CIRCLE":
                cx = _number(entity.get("center_x"), field="円中心X座標")
                cy = _number(entity.get("center_y"), field="円中心Y座標")
                radius = abs(_number(entity.get("radius"), field="円半径"))
                left, top = point(cx - radius, cy + radius)
                right, bottom = point(cx + radius, cy - radius)
                rect = (left, top, right, bottom)
                if regions and right - left > long_side * 2:
                    draw_large_circle(draw, image.size, rect, ink)
                elif right >= 0 and bottom >= 0 and left < canvas_width and top < canvas_height:
                    draw.ellipse(rect, outline=ink, width=1)
            elif kind == "TEXT":
                text_entities.append(entity)

        font_path = JwwPreprocessService._font_path()
        if font_path is None:
            logger.warning("JWW描画用フォントが見つからないためPillow既定フォントを使用します")
        font_cache: dict[int, ImageFont.ImageFont] = {}

        def font_for(height: float) -> ImageFont.ImageFont:
            size = max(6, min(160, round(height * scale * 0.92)))
            if size not in font_cache:
                font_cache[size] = (
                    ImageFont.truetype(str(font_path), size=size)
                    if font_path is not None
                    else ImageFont.load_default(size=size)
                )
            return font_cache[size]

        for entity in text_entities:
            content = str(entity.get("content") or "")
            if not content:
                continue
            x, y = point(entity.get("x"), entity.get("y"))
            height = abs(_number(entity.get("height") or 2.5, field="文字高さ"))
            rotation = _number(entity.get("rotation") or 0.0, field="文字角度") % 360.0
            if regions:
                # 画面をまたぐ文字を残し、遠くの文字を巨大な座標で描画しない。
                extent = 320 * (len(content) + 1)
                if not (-extent <= x <= canvas_width + extent
                        and -extent <= y <= canvas_height + extent):
                    continue
            font = font_for(height)
            if rotation < 0.5 or rotation > 359.5:
                draw.text((x, y), content, font=font, fill=(0, 0, 0), anchor="ls")
                continue

            glyph_box = font.getbbox(content)
            text_width = max(1, glyph_box[2] - glyph_box[0] + 8)
            text_height = max(1, glyph_box[3] - glyph_box[1] + 8)
            text_image = Image.new("RGBA", (text_width, text_height), (255, 255, 255, 0))
            text_draw = ImageDraw.Draw(text_image)
            text_draw.text(
                (4 - glyph_box[0], 4 - glyph_box[1]),
                content,
                font=font,
                fill=(0, 0, 0, 255),
            )
            rotated = text_image.rotate(
                rotation,
                expand=True,
                resample=Image.Resampling.BICUBIC,
            )
            image.paste(rotated, (x, y - rotated.height), rotated)

        if regions:
            mask_regions(image, regions, point)
        output = io.BytesIO()
        image.save(output, format="PNG", optimize=True)
        meta.update({
            "original_bbox": original,
            "bbox": bounds,
            "jww_regions": regions,
            "suggested_region": suggestion,
            "jww_region_warning": warning,
            "margin_pixels": margin,
            "image_width": canvas_width,
            "image_height": canvas_height,
            "scale_pixels_per_unit": scale,
            "render_long_side": long_side,
            "use_tiled_extraction": use_tiled_extraction,
        })
        return output.getvalue(), meta
