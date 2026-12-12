"""部材符号表サービス（AI 2段階読み取りの第1段・2026-07-28 フェーズ1-2）

役割:
- 断面リスト頁のAI読み取り結果を member_schedules へ保存（人間上書き行は保護）
- 伏図取込時に部材符号（name）で寸法を引当てる

2026-08-02 段階2-3（階別断面）:
    実図面の柱リストは同一符号が階ごとに違う断面を持つ（UACJ p36: C1 が
    9F=900×900 / 2F=900×1000 / 1F=1000×1050）。保存も引当も階（floor_scope）
    を鍵に含める。階を特定しない行は「共通」に入り、その階の断面が無いときの
    フォールバックになる。**階も共通も無い符号は既定値で埋めない**
    （他階の断面を勝手に流用しない＝推測で金額を動かさない）。
"""
import logging
import math
import re
import unicodedata
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.exceptions import ValidationError
from src.db.models import FLOOR_SCOPE_COMMON, MemberSchedule, Project

logger = logging.getLogger(__name__)

# 符号接頭辞→部材型の正典対応（プロンプトと同一。AI応答の member_type が壊れていた時の保険）
_TYPE_BY_PREFIX = (
    ("FG", "FGB"), ("CG", "GIR"), ("G", "GIR"), ("B", "BEM"),
    ("C", "COL"), ("W", "WAL"), ("S", "SLB"),
)
# 鉄骨の部材（型枠の対象外）。符号表には残す: 伏図に同じ符号が出た時に「RC の梁」として部材にしないため。
# 2026-11-11 実測: 鉄骨部材リストの sb20・SB1 などが RC の梁（BEM）として保存されていた
STEEL_TYPE = "STL"
STEEL_REMARK = "鉄骨（型枠の対象外）"
_STEEL_MATERIALS = {"S", "STEEL", "鉄骨", "S造"}
_BEAM_FAMILY = {"GIR", "BEM"}
_ALLOWED_TYPES = {"COL", "GIR", "BEM", "WAL", "SLB", "FGB", "FND", "OTH", STEEL_TYPE}


def _confidence(value, default: float = 0.5) -> float:
    """0は低確信度という有効値。欠落・不正値を確認済みへ引き上げない。"""
    if value is None or isinstance(value, bool):
        return default
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return number if math.isfinite(number) and 0 <= number <= 1 else default


def _dimension_m(value, field: str) -> float | None:
    """断面表のmm契約を一度だけ換算する。単位付き文字列を推測解釈しない。"""
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        number = float("nan")
    if isinstance(value, bool) or not math.isfinite(number) or number < 0:
        raise ValidationError(
            f"断面表の数値が不正です（{field}）。mm単位の数値を確認して再読取してください。",
            details={"field": field},
        )
    return number / 1000.0 if number else None


# 梁の字が小文字の b の符号（基礎小梁 Fb235・片持ちの基礎小梁 cFb101・小梁 b1・sb1。頭の階の数字 2b1 も）。
# 大文字の B（FB1・B1）は入れない（図面によって基礎梁・大梁）。一覧の符号は normalize_symbol で大文字に寄せるので、
# 見分けられるのは部材の名前（図面の文字どおり）だけ（描き方の知識 35）
SMALL_BEAM_SYMBOL = re.compile(r"^\d{0,2}[A-Za-z]{0,2}b\d{1,3}[A-Za-z]{0,2}$")


def is_small_beam_symbol(name) -> bool:
    """部材の名前（図面の文字どおり）が、梁の字を小文字の b で書いた符号（基礎小梁・小梁）か（描き方の知識 35）"""
    text = unicodedata.normalize("NFKC", name if isinstance(name, str) else "").strip()
    return bool(SMALL_BEAM_SYMBOL.match(text))


def normalize_symbol(symbol: str) -> str:
    """部材符号の正規化: 全角→半角・大文字化・空白/ハイフン類の除去。

    図面の「C-1」「Ｃ１」「C 1」を全て「C1」に寄せ、保存側と引当側で同じ鍵にする。
    """
    if not symbol:
        return ""
    s = unicodedata.normalize("NFKC", str(symbol)).upper()
    return re.sub(r"[\s\-‐－_・]", "", s)


_FLOOR_RANGE = re.compile(r"^(\d{1,2})(?:F|階)?[~〜\-－](\d{1,2})(?:F|階)$")


def split_floor_scopes(floor: str | None) -> list[str | None]:
    """断面リストの行の「階」が複数の階を指す時に、階ごとに分ける。

    「2〜4階」「2F〜4F」→ 2F・3F・4F、「2,3F」「2F・3F」→ 2F・3F。1 つの階・空・開けない書き方（「RF〜PH」など）はそのまま。
    分けないと「2F〜4F」という 1 つの階の名前で保存され、伏図の 2F・3F・4F のどれにも引き当たらない。
    """
    if floor is None:
        return [None]
    text = re.sub(r"\s", "", unicodedata.normalize("NFKC", str(floor)).upper())
    match = _FLOOR_RANGE.match(text)
    if match and int(match.group(1)) < int(match.group(2)) <= int(match.group(1)) + 60:
        return [f"{number}F" for number in range(int(match.group(1)), int(match.group(2)) + 1)]
    parts = [part for part in re.split(r"[,、・/／]", text) if part]
    if len(parts) > 1 and all(re.fullmatch(r"(?:B|M|PH)?\d{1,2}(?:F|階)?|R(?:F|階)?|PH(?:F|階)?", part) for part in parts):
        return [part.replace("階", "F") if part.endswith(("F", "階")) else f"{part}F" for part in parts]
    return [floor]


def normalize_floor_scope(scope: str | None) -> str:
    """階スコープの正規化: 全角→半角・大文字化・空白除去。空なら「共通」。

    値は Floor.name と同じ表記（"2F" "PH" 等）を使う。図面側の「２Ｆ」「2f」を
    同じ鍵に寄せ、保存側（断面リスト頁）と引当側（伏図の階）で一致させる。
    符号（normalize_symbol）と違いハイフンは残す（"B-1F" と "B1F" は別の階表記で、
    寄せる根拠が無い）。列長 16 に収まらない表記は先頭 16 文字で切る。
    """
    if scope is None:
        return FLOOR_SCOPE_COMMON
    s = unicodedata.normalize("NFKC", str(scope)).upper()
    s = re.sub(r"\s", "", s)
    if not s:
        return FLOOR_SCOPE_COMMON
    return s[:16]


def _is_steel(row: dict) -> bool:
    """AI が「鉄骨の部材」と答えた行か（material が無い古い形の応答は RC として扱う）"""
    material = unicodedata.normalize("NFKC", str(row.get("material") or "")).strip().upper()
    return material in _STEEL_MATERIALS or str(row.get("member_type") or "").strip().upper() == STEEL_TYPE


def _source_text(symbol: object) -> str:
    """大文字・小文字の違いだけを残した符号（空白・ハイフン・全角半角の違いは寄せる）"""
    text = unicodedata.normalize("NFKC", str(symbol or ""))
    return re.sub(r"[\s\-‐－_・]", "", text)


def _remarks(remarks: object, list_title: object, steel: bool) -> str | None:
    """寸法の原文に、出所の表の見出しと鉄骨の印を添える（列の長さ 255 に収める）"""
    parts = []
    if steel:
        parts.append(STEEL_REMARK)
    if remarks:
        parts.append(str(remarks).strip())
    if list_title:
        parts.append(f"［{str(list_title).strip()}］")
    text = " ".join(part for part in parts if part)
    return text[:255] or None


def _infer_type(symbol: str, ai_type: str | None) -> str:
    if ai_type in _ALLOWED_TYPES:
        return ai_type
    # 階プレフィクス（2C1 等）を外してから接頭辞判定
    body = re.sub(r"^\d+", "", symbol)
    for prefix, t in _TYPE_BY_PREFIX:
        if body.startswith(prefix):
            return t
    return "OTH"


class MemberScheduleService:

    @staticmethod
    async def lock_project(db: AsyncSession, project_id: UUID, org_id: UUID | None = None) -> None:
        """全ての断面変更・反映で案件を先にロックし、待機中に承認された案件を保護する。"""
        stmt = select(Project).where(Project.id == project_id)
        if org_id is not None:
            stmt = stmt.where(Project.organization_id == org_id)
        project = await db.scalar(stmt.with_for_update().execution_options(populate_existing=True))
        if project is None:
            raise HTTPException(404, "プロジェクトが見つかりません")
        if (project.settings or {}).get("status") == "approved":
            raise HTTPException(409, "承認済みの案件です。承認を解除してから編集してください。")

    @staticmethod
    async def floor_scope_for_floor(db: AsyncSession, floor_id: UUID) -> str | None:
        """階ID → 階スコープ（"2F" 等）。引けなければ None。

        None は「階が分からない」であって「共通」ではない。呼び出し側は
        共通の断面だけで引当てる（推測の階名を作らない）。
        """
        from src.db.models import Floor
        name = (await db.execute(
            select(Floor.name).where(Floor.id == floor_id)
        )).scalar_one_or_none()
        return normalize_floor_scope(name) if name else None

    @staticmethod
    async def project_floor_names(db: AsyncSession, project_id: UUID) -> list[str]:
        """案件の階の名前（低い階から）。断面リストの「階」を、この中から AI に選ばせるために渡す"""
        from src.db.models import Floor
        return [name for name in (await db.execute(
            select(Floor.name).where(Floor.project_id == project_id).order_by(Floor.elevation, Floor.name)
        )).scalars().all() if name]

    @staticmethod
    async def save_extracted(
        db: AsyncSession, project_id: UUID, schedules: list[dict],
        source_page: int | None = None, floor_scope: str | None = None,
        org_id: UUID | None = None,
    ) -> dict:
        """AI抽出結果を保存する。人間が上書きした行（is_manual）は再読取でも消さない。

        floor_scope: この断面リスト頁が属する階（"2F" 等）。指定が無ければ「共通」。
            行ごとに階が違う表（1 枚に 2 階〜R 階が並ぶ大梁リスト・柱リスト）は、AI が行ごとに
            "floor" を返す（2026-11-11。古い形の "floor_scope" も受ける）。行の階があればそちらを優先する。

        鉄骨の部材（material が "S"）は種類 STL・寸法なしで保存する（型枠の対象外。伏図の同じ符号を部材にしない）。
        大文字と小文字だけが違う符号（b1 と B1）は同じ鍵になって区別できない。黙って上書きせず、
        後から出た方は保存せずに case_collisions で返す（呼び出し側が人へ知らせる）。
        戻り値: saved / skipped_manual / steel（鉄骨として保存した行数）/ floors（保存した階の一覧）/ case_collisions。
        """
        # 複数の階にまたがる行（「2〜4階」）は、階ごとの行にしてから保存する
        schedules = [
            {**s, "floor": floor, "floor_scope": None} if len(floors) > 1 else s
            for s in schedules
            for floors in [split_floor_scopes(s.get("floor_scope") or s.get("floor"))]
            for floor in floors
        ]
        # 全行の入力を先に検証し、途中の不正値で先行行だけを書き換えない。
        dimensions = [
            (_dimension_m(s.get("width_mm"), f"schedules[{i}].width_mm"),
             _dimension_m(s.get("depth_mm"), f"schedules[{i}].depth_mm"))
            for i, s in enumerate(schedules)
        ]
        page_scope = normalize_floor_scope(floor_scope)
        # 読取の完了を待つ間はロックしない。保存時点の手修正を読み直して保護する。
        await MemberScheduleService.lock_project(db, project_id, org_id)
        existing = {
            (row.floor_scope, row.symbol): row
            for row in (await db.execute(
                select(MemberSchedule).where(MemberSchedule.project_id == project_id)
                .execution_options(populate_existing=True)
            )).scalars().all()
        }

        saved = 0
        skipped_manual = 0
        steel_rows = 0
        scopes_saved: set[str] = set()
        source_texts: dict[tuple[str, str], str] = {}
        case_collisions: list[dict] = []
        for s, (width, depth) in zip(schedules, dimensions):
            symbol = normalize_symbol(s.get("symbol") or "")
            if not symbol:
                continue
            row_floor = s.get("floor_scope") or s.get("floor")
            row_scope = normalize_floor_scope(row_floor) if row_floor else page_scope
            source_text = _source_text(s.get("symbol"))
            first_text = source_texts.setdefault((row_scope, symbol), source_text)
            if first_text != source_text:
                case_collisions.append({"floor_scope": row_scope, "kept": first_text, "skipped": source_text})
                continue
            steel = _is_steel(s)
            row_values = dict(
                member_type=STEEL_TYPE if steel else _infer_type(symbol, s.get("member_type")),
                width=None if steel else width,
                depth=None if steel else depth,
                remarks=_remarks(s.get("remarks"), s.get("list_title"), steel),
                source_page=source_page,
                confidence=_confidence(s.get("confidence")),
                is_manual=False,
            )
            row = existing.get((row_scope, symbol))
            if row is not None:
                if row.is_manual:
                    skipped_manual += 1
                    continue
                for k, v in row_values.items():
                    setattr(row, k, v)
            else:
                new_row = MemberSchedule(id=uuid4(), project_id=project_id,
                                         floor_scope=row_scope, symbol=symbol, **row_values)
                db.add(new_row)
                # 同一頁に同じ (階, 符号) が2度出た場合に2行目で一意制約違反にならないよう、
                # 追加した行も既知として持つ（後勝ちで上書き）
                existing[(row_scope, symbol)] = new_row
            saved += 1
            steel_rows += int(steel)
            scopes_saved.add(row_scope)

        await db.commit()
        if case_collisions:
            logger.warning("符号表: 大文字と小文字だけが違う符号が %d 組あり、後から出た方を保存していません", len(case_collisions))
        return {"saved": saved, "skipped_manual": skipped_manual, "steel": steel_rows,
                "floors": sorted(scopes_saved), "case_collisions": case_collisions}

    @staticmethod
    def _apply_section(m: dict, row) -> None:
        """符号表の断面寸法を部材へ書き戻す（部材型ごとに入れ先が違う）。

        符号表プロンプトの契約:
          梁・柱 → width_mm = b（幅） / depth_mm = D（せい）
          壁・スラブ → width_mm = 厚み t のみ（depth_mm は null）

        一方、伏図側は壁・スラブの「厚み」を別の軸に持つ:
          壁   → 厚みは width か depth（プロンプト本文と例示データで指示が割れている）
          スラブ → 厚みは height（平面寸法が width/depth）

        旧実装は型を見ずに width_mm を width へ入れていたため、**壁の長さが厚みで
        上書きされて消えていた**（実測: 長さ6.0×高さ3.0の壁 36.0m² → 1.08m²）。
        厚みは必ず「厚みの軸」へ書く。
        """
        mtype = (m.get("type") or "").upper()
        t = row.width  # 壁・スラブでは厚み、それ以外では b

        if mtype == "SLB":
            # スラブ厚は height（平面寸法 width/depth は伏図の読み取りが正典）
            if t is not None:
                m["height"] = t
            return

        if mtype == "WAL":
            # 壁厚は width / depth のうち薄い側。長さ側は絶対に触らない
            if t is not None:
                w0 = float(m.get("width") or 0.0)
                d0 = float(m.get("depth") or 0.0)
                if d0 <= w0:
                    m["depth"] = t
                else:
                    m["width"] = t
            return

        # 柱・梁: b×D をそのまま
        if row.width is not None:
            m["width"] = row.width
        if row.depth is not None:
            m["depth"] = row.depth
            # 梁のせいは height が正典（_calc_beam の側面積 = せい×スパン×2）。
            # 断面リストで D を確定したのに height が伏図読みのままだと、
            # 側面積だけ古い値で計算される（符号表引当の効果が半分しか出ない）
            if mtype in ("GIR", "BEM", "FGB"):
                m["height"] = row.depth

    @staticmethod
    def _lookup_in_scope(rows: list, scope: str, symbol: str):
        """指定スコープ内で符号を引く。完全一致 → 階プレフィクス付きの一意候補。

        階プレフィクス（2C1）フォールバックは、符号表側が階を符号名に埋め込んで
        いる図面（floor_scope が「共通」のまま 2C1/3C1 と並ぶ）への互換で残す。
        候補が複数あれば引当てない（誤寸法より未確定を選ぶ）。
        """
        in_scope = [r for r in rows if r.floor_scope == scope]
        for r in in_scope:
            if r.symbol == symbol:
                return r
        suffix_hits = [r for r in in_scope
                       if r.symbol != symbol
                       and re.fullmatch(r"\d+" + re.escape(symbol), r.symbol)]
        return suffix_hits[0] if len(suffix_hits) == 1 else None

    @staticmethod
    async def apply_to_members(
        db: AsyncSession, project_id: UUID, members_data: list[dict],
        floor_scope: str | None = None,
    ) -> tuple[list[dict], int, int]:
        """伏図の部材リストに符号表の寸法を引当てる。

        引当の順序（2026-08-02 段階2-3 で階を最優先に）:
          1. その階（floor_scope）の断面 … 実図面の柱リストは階ごとに断面が違う
          2. 「共通」の断面        … 階別に分かれていない表からのフォールバック
          3. 上記いずれも無ければ**引当てない**。他階の断面は流用しない
             （9F の 900×900 を 2F の柱に入れると数量が黙って狂う）
        各段階の中では 完全一致 → 階プレフィクス付き符号（2C1）の一意候補 の順。

        引当てた部材には出所を残す（呼び出し側が ai_extracted と根拠に書く）:
          _schedule_symbol / _schedule_scope（使った階）/
          _schedule_scope_source: "floor"（その階）| "common"（共通で代用）
        引当てられなかった部材:
          _schedule_status = "unresolved_floor" … 表に符号はあるが該当階も共通も無い
                             ＝要確認（needs_review）にする対象
          _schedule_status = "missing"          … 表にその符号自体が無い（従来どおり無処理）
          _schedule_status = "steel"            … 表では鉄骨の部材（型枠の対象外。呼び出し側が部材から外す）
        大梁か小梁かは、伏図の見た目より断面リストの表の見出しが確か（同じ符号を階によって違う種類と
        読むことがある・2026-11-11 実測）。伏図の読みが大梁・小梁のどちらかで、表がもう一方の時は表に合わせ、
        元の読みを _type_before_schedule に残す。それ以外の食い違い（柱と梁など）は従来どおり要確認。
        戻り値: (members_data, 引当件数, 符号表の行数)。
        行数 0（表が未読込）と「表はあるが引当 0 件」を呼び出し側が区別し、
        前者は W_SCHEDULE_EMPTY 警告として人間に届ける（2026-07-30 WS-B）
        """
        rows = (await db.execute(
            select(MemberSchedule).where(MemberSchedule.project_id == project_id)
            .execution_options(populate_existing=True)
        )).scalars().all()
        return MemberScheduleService.apply_rows(rows, members_data, floor_scope)

    @staticmethod
    def apply_rows(rows, members_data: list[dict], floor_scope: str | None) -> tuple[list[dict], int, int]:
        """取込・保存済みの伏図の照合で、同じ階・符号・断面の規則を使う。"""
        if not rows:
            return members_data, 0, 0

        floor = normalize_floor_scope(floor_scope) if floor_scope else None
        # 探索順。階が分からない取込（階名が取れない・手動API）は「共通」だけを見る
        scopes: list[tuple[str, str]] = []
        if floor and floor != FLOOR_SCOPE_COMMON:
            scopes.append((floor, "floor"))
        scopes.append((FLOOR_SCOPE_COMMON, "common"))
        all_scopes = {r.floor_scope for r in rows}

        matched = 0
        unresolved = 0
        for m in members_data:
            m.setdefault("_plan_read", {
                field: m.get(field) for field in
                ("width", "depth", "height", "confidence", "name", "type")
            })
            symbol = normalize_symbol(m.get("name") or "")
            if not symbol:
                continue
            row = None
            source = None
            for scope, kind in scopes:
                row = MemberScheduleService._lookup_in_scope(rows, scope, symbol)
                if row is not None:
                    source = kind
                    break
            if row is None:
                # 他の階には断面がある符号か？ ＝「階が違うだけで値はある」状態。
                # ここで他階の値を使うと誤寸法が黙って入るので使わず、要確認に落とす
                other = [s for s in all_scopes
                         if s not in {sc for sc, _ in scopes}
                         and MemberScheduleService._lookup_in_scope(rows, s, symbol) is not None]
                if other:
                    m["_schedule_status"] = "unresolved_floor"
                    m["_schedule_other_scopes"] = sorted(other)
                    unresolved += 1
                else:
                    m["_schedule_status"] = "missing"
                continue
            if row.member_type == STEEL_TYPE:
                m["_schedule_status"] = "steel"
                m["_schedule_symbol"] = row.symbol
                m["_schedule_conflict"] = {"scope": row.floor_scope, "symbol": row.symbol, "page": row.source_page}
                continue
            if (row.member_type != m.get("type")
                    and row.member_type in _BEAM_FAMILY and m.get("type") in _BEAM_FAMILY):
                m["_type_before_schedule"] = m.get("type")
                m["type"] = row.member_type
            if row.member_type != m.get("type"):
                m["_schedule_status"] = "type_mismatch"
                m["_schedule_conflict"] = {"scope": row.floor_scope, "symbol": row.symbol, "page": row.source_page}
                m["_input_review_reason"] = (
                    "伏図と符号表の部材種別が一致しません。符号と断面の対応を確認してください"
                )
                m["confidence"] = min(_confidence(m.get("confidence")), 0.5)
                continue
            MemberScheduleService._apply_section(m, row)
            # 符号一致は配置・符号読取の正しさまで証明しない。
            # 二つの読取根拠の低い方を保持し、実務者の確認済みと混同しない。
            m["confidence"] = min(_confidence(m.get("confidence")), _confidence(row.confidence))
            m["_schedule_evidence"] = {
                "id": str(row.id), "symbol": row.symbol, "floor_scope": row.floor_scope,
                "source_page": row.source_page, "confidence": row.confidence,
                "is_manual": row.is_manual,
                "dimensions_m": {"width": row.width, "depth": row.depth, "height": row.height},
            }
            m["_schedule_symbol"] = row.symbol
            m["_schedule_scope"] = row.floor_scope
            m["_schedule_scope_source"] = source
            m["_schedule_status"] = "matched"
            matched += 1

        logger.info(
            f"符号表引当: {matched}/{len(members_data)} 件"
            f"（表 {len(rows)} 行・階 {floor or '指定なし'}・"
            f"該当階なしで要確認 {unresolved} 件）")
        return members_data, matched, len(rows)
