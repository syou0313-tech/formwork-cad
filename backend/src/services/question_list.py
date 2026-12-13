"""質問の一覧（C4・条件 2・2026-11-22）。

今ある「人に何かを求める検査」（積算準備・確定前の確認・見張り・壁の質問・頁の確かめ）の結果を、聞く順の 7 段
（建物の条件 → 通り芯 → 図面の割り当て → 部材リスト → 伏図の読取確認 → 積算と要確認 → 承認と帳票）と、
段 5 の中の部材の順（基礎 → 基礎梁 → 柱 → 梁 → 床板 → 壁 → そのほか）で 1 本に並べる。

新しい判定はしない（完成の線 第 4 項 8）。各検査の結果を写して段を付けるだけ。段の付け方の表はこのファイルだけに置く。
推奨の答えが無い質問は recommended を None のまま出す（画面は「推奨なし」と出す。推奨を作るのは C5・C6）。
読み取れなかった入口は failed_sources に残し、ほかの行は出す（黙って抜かない）。DB は見ない（純関数）。
"""
from __future__ import annotations

import math
from typing import Any

VERSION = 1

STAGES: tuple[tuple[int, str], ...] = (
    (1, "建物の条件"),
    (2, "通り芯"),
    (3, "図面の割り当て"),
    (4, "部材リスト"),
    (5, "伏図の読取確認"),
    (6, "積算と要確認"),
    (7, "承認と帳票"),
)
STAGE_TITLES: dict[int, str] = dict(STAGES)
# 個別に聞く積算の設定（土間と基礎梁の取り合い・2026-11-24）
SLAB_BEAM_KEY = "slab_beam_contact"

# 段 5 の中の部材の順（基礎から上へ）。None は部材に寄らない行（段の先頭に出す）
MEMBER_ORDER: dict[str | None, int] = {
    None: 0, "foundation": 1, "foundation_beam": 2, "column": 3, "beam": 4, "slab": 5, "wall": 6, "other": 7,
}
MEMBER_TITLES = {"foundation": "基礎", "foundation_beam": "基礎梁", "column": "柱", "beam": "梁",
                 "slab": "床板", "wall": "壁", "other": "そのほか"}

# 積算準備の項目 → (段, 部材, 移る画面)。ok の項目は出さない（calculation_settings だけ別に扱う）
READINESS_STAGE: dict[str, tuple[int, str | None, str]] = {
    "columns": (1, "column", "calculation_settings"),
    "floors_share_elevation": (1, None, "readiness"),
    "grid_duplicates": (2, None, "readiness"),
    "grid_total_mismatch": (2, None, "readiness"),
    "drawing_stored": (3, None, "import_wizard"),
    "last_import": (3, None, "readiness"),
    "schedule": (4, None, "import_wizard"),
    "members": (5, None, "import_wizard"),
    "needs_review": (5, None, "readiness"),
    "base_slab_candidates": (5, "slab", "readiness"),
    "base_slab_defaults": (5, "slab", "readiness"),
    "unreflected_openings": (5, "wall", "readiness"),
    "opening_placement": (5, "wall", "readiness"),
    "openings_missing": (5, "wall", "readiness"),
    "calculation_stale": (6, None, "calculate"),
    "small_opening_threshold": (6, None, "readiness"),
}
# 別の入口の行で出すので、積算準備からは写さない項目（同じ問いを 2 回出さない）
READINESS_SKIP = {"calculation_settings", "calculation_scope", "watch_suspicions"}

# 確定前の確認の code → (段, 部材)。既定は段 6（積算と要確認）
SCOPE_STAGE: dict[str, tuple[int, str | None]] = {
    "INPUT_REVIEW_REQUIRED": (5, None),
    "MISSING_REQUIRED_DIMENSIONS": (5, None),
    "REPEATED_MEMBER_COUNT": (5, None),
    "STAIR_FACE_NOT_COUNTED": (5, "other"),
}
# 積算準備・頁の確かめ・見張りの行と同じ問い（写さない）
SCOPE_SKIP = {"WATCH_SUSPICIONS_UNRESOLVED", "FLOORS_SHARE_ELEVATION", "RECALCULATION_REQUIRED",
              "DRAWING_COVERAGE_REVIEW_REQUIRED", "UNREFLECTED_OPENINGS", "NO_MEMBERS"}

# 見張りの種類 → (段, 部材)。表に無い種類は段 5「そのほか」に置き、unmapped_kinds に名前を残す
WATCH_STAGE: dict[str, tuple[int, str | None]] = {
    "drawing_set": (3, None),
    "off_grid_beams": (2, "beam"),
    "beam_framing": (2, "beam"),
    "discard_symbols": (4, None),
    "discard_steel": (4, None),
    "discard_columns": (4, "column"),
    "discard_answers": (4, None),
    "discard_zone": (4, None),      # 拾う工区の外として読まなかった所（板 T-K0 の (4)）
    "expected_equipment": (5, "foundation"),
    "equipment_review": (5, "foundation"),
    "floor_fill": (5, "foundation_beam"),
    "lowest_columns": (5, "column"),
    "connectivity": (5, "beam"),
    "beam_tops": (5, "beam"),
    "floor_coverage": (5, "slab"),
    "slab_tops": (5, "slab"),
    "slab_legend": (5, "slab"),
    "void_slab": (5, "slab"),
    "underfloor_beams": (5, "beam"),
    "beam_depth_sums": (5, "beam"),
    "column_stubs": (5, "column"),
    "footing_dims": (5, "foundation"),
    "plan_sections": (5, "wall"),
    "section_reconciliation": (5, "wall"),
    "ground_slab_contacts": (5, "foundation_beam"),
    "base_slab_candidates": (5, "slab"),
    "expected_walls": (5, "wall"),
    "wall_answer_asks": (5, "wall"),
    "expected_stairs": (5, "other"),
    "expected_parapet": (5, "other"),
    "expected_elevator": (5, "other"),
    "expected_kind": (5, "other"),
    "position_drift": (5, "other"),
    "fallback_formula": (6, None),
    "fallback_level": (6, None),
}

# 壁の質問で目が要る区間（画面 wallQuestionsModel.NEEDS_LOOK と同じ。推奨と違う区間も数える）
WALL_NEEDS_LOOK = {"unanswered", "ask", "unmatched", "stale"}

OPEN = "open"        # 答え・確かめが要る
DONE = "done"        # 答えた・片付いた
DEFAULT = "default"  # 既定の値で進んでいる（人が選んでいない）
INFO = "info"        # 数えていない・知らせるだけ


def _row(stage: int, source: str, key: str, title: str, *, member: str | None = None, state: str = OPEN,
         detail: str | None = None, count: int | None = None, recommended: str | None = None,
         target: str | None = None, target_key: str | None = None, level: str | None = None,
         low_m2: float | None = None, high_m2: float | None = None) -> dict[str, Any]:
    # 画面は文字として出すので、文字でない値は写さない（無い物は None のまま）
    detail = detail if isinstance(detail, str) and detail else None
    recommended = str(recommended) if recommended not in (None, "") else None
    return {"id": f"{source}:{key}", "stage": stage, "stage_title": STAGE_TITLES[stage], "member": member,
            "member_title": MEMBER_TITLES.get(member) if member else None, "source": source, "key": key,
            "title": str(title), "detail": detail, "count": count, "state": state, "recommended": recommended,
            "target": target, "target_key": target_key, "level": level, "low_m2": low_m2, "high_m2": high_m2}


def _settings_rows(readiness: dict, explicit: set[str], titles: dict, labels: dict) -> list[dict]:
    item = next((i for i in readiness.get("items") or [] if i.get("key") == "calculation_settings"), None)
    if not item:
        return []
    settings = item.get("settings") or {}
    rows = []
    structure = settings.get("structure_type")
    if structure:
        value, default = structure.get("value"), structure.get("default")
        label = labels.get("structure_type", {}).get(value, str(value))
        rows.append(_row(
            1, "settings", "structure_type", titles.get("structure_type", "構造の種類"),
            state=DONE if "structure_type" in explicit else DEFAULT,
            detail=(f"今の値: {label}" + ("（案件で選んだ値）" if "structure_type" in explicit
                                          else "（既定のまま。図面の構造の種類と合うか確かめてください）")),
            recommended=labels.get("structure_type", {}).get(default, str(default)),
            target="calculation_settings", target_key="structure_type"))
    contact = settings.get(SLAB_BEAM_KEY)
    members = item.get("slab_beam_contact_members")
    if contact and isinstance(members, dict):
        # 土間と基礎梁の両方がある案件だけ個別に聞く（2026-11-24 翔さん決定 04:1x・問 C-008）。既定は基準どおり「引く」
        value, default = contact.get("value"), contact.get("default")
        label = labels.get(SLAB_BEAM_KEY, {}).get(value, str(value))
        rows.append(_row(
            5, "settings", SLAB_BEAM_KEY, "土間は基礎梁の後に打ちますか（土間が接する基礎梁の側面）",
            member="foundation_beam", count=members.get("slabs"),
            state=DONE if SLAB_BEAM_KEY in explicit else DEFAULT,
            detail=(f"土間 {members.get('slabs')} 枚・基礎梁 {members.get('beams')} 本。今の値: {label}"
                    + ("（案件で選んだ値）" if SLAB_BEAM_KEY in explicit
                       else "（既定のまま。後打ちなら「引かない」を選ぶと、土間が接する基礎梁の側面も型枠に数えます）")),
            recommended=labels.get(SLAB_BEAM_KEY, {}).get(default, str(default)),
            target="calculation_settings", target_key=SLAB_BEAM_KEY))
    rest = [key for key in settings if key != "structure_type"]
    if rest:
        chosen = [key for key in rest if key in explicit]
        rows.append(_row(
            6, "settings", "quantity_options", "積算の設定（基準で決まらない扱い）",
            state=DONE if len(chosen) == len(rest) else DEFAULT, detail=item.get("hint_ja"),
            count=len(rest), recommended="既定（基準どおり）", target="calculation_settings"))
    return rows


def _readiness_rows(readiness: dict) -> list[dict]:
    rows = []
    for item in readiness.get("items") or []:
        key = item.get("key")
        if key in READINESS_SKIP or item.get("level") == "ok":
            continue
        stage, member, target = READINESS_STAGE.get(key, (6, None, "readiness"))
        # 既定で進んでいる項目（底盤の既定など・決定 27）は答えを求めない
        state = DEFAULT if item.get("state") == DEFAULT else OPEN
        rows.append(_row(stage, "readiness", key, item.get("label_ja") or key, member=member, state=state,
                         detail=item.get("overcount_ja") or item.get("hint_ja"), count=item.get("count"),
                         target=target, target_key=key, level=item.get("level")))
    return rows


def _dimension_rows(issues: list[dict], details: dict) -> list[dict]:
    """同じ階・種類・符号で不足欄と直し方が同じ部材だけまとめる。古い結果も別の部材の案内を流用しない。"""
    from src.services.calculation_report_service import ALL_MEMBER_TYPES
    from src.services.member_input_requirements import DIMENSION_LABELS_JA

    types = dict(ALL_MEMBER_TYPES)
    groups: dict[tuple, list[dict]] = {}
    for issue in issues:
        info = details.get(str(issue.get("member_id"))) or {}
        fields = tuple(info.get("fields") or ())
        key = (info.get("floor_id"), info.get("floor_name"), info.get("type"), issue.get("member_name"),
               fields, info.get("locked"), None if fields else issue.get("hint_ja"))
        groups.setdefault(key, []).append(issue)
    rows = []
    for (floor_id, floor_name, kind, name, fields, locked, hint), group in groups.items():
        label = "　".join(str(v) for v in (floor_name, types.get(kind, kind), name or "符号なし") if v)
        if fields:
            missing = "、".join(DIMENSION_LABELS_JA.get(field, field) for field in fields)
            where = "部材のプロパティ" if locked or kind == "STR" else "読取確認"
            hint = f"{missing}が未入力または不正です。{where}で寸法を確認し、修正後に再計算してください。"
        row = _row(5, "scope", "MISSING_REQUIRED_DIMENSIONS", f"{label} の寸法不足",
                   detail=hint, count=len(group), level="blocker",
                   target="reading_review" if floor_id else "approval", target_key=floor_id)
        row["id"] += f":{group[0].get('member_id') or len(rows)}"
        rows.append(row)
    return rows


def _scope_rows(scope: dict | None) -> list[dict]:
    grouped: dict[str, list[dict]] = {}
    for issue in (scope or {}).get("issues") or []:
        code = issue.get("code")
        if code and code not in SCOPE_SKIP:
            grouped.setdefault(code, []).append(issue)
    rows = []
    for code, issues in grouped.items():
        if code == "MISSING_REQUIRED_DIMENSIONS":
            rows.extend(_dimension_rows(issues, (scope or {}).get("missing_dimensions") or {}))
            continue
        stage, member = SCOPE_STAGE.get(code, (6, None))
        first = issues[0]
        names = [str(i["member_name"]) for i in issues if i.get("member_name")]
        detail = first.get("hint_ja") or ""
        # 入力確認にも個別の不足寸法が載る。理由が異なる時は先頭の部材の説明を全員に付けない。
        if any((issue.get("hint_ja") or "") != detail for issue in issues):
            detail = "部材ごとに確認内容が異なります。承認画面でそれぞれの内容を確認してください。"
        if names:
            detail = f"{'・'.join(names[:5])}{f' ほか {len(names) - 5} 件' if len(names) > 5 else ''}。{detail}"
        rows.append(_row(stage, "scope", code, first.get("message_ja") or code, member=member,
                         detail=detail or None, count=len(issues), target="approval", target_key=code,
                         level="blocker" if any(i.get("level") == "blocker" for i in issues) else first.get("level")))
    return rows


def _watch_rows(watch: dict | None, unmapped: set[str]) -> list[dict]:
    rows = []
    if not watch:
        return rows
    if watch.get("error") or watch.get("failed_watches"):
        failed = [f for f in watch.get("failed_watches") or [] if isinstance(f, dict)]
        names = "・".join(str(f.get("label") or f.get("watch") or "") for f in failed)
        rows.append(_row(5, "watch", "failed", "見落としの疑いを確かめられなかった見張り",
                         detail=("見張りの処理に失敗しました（数量は変わりません）" if watch.get("error")
                                 else f"確かめられなかった見張り {len(failed)} 件（{names}）"),
                         count=None if watch.get("error") else len(failed), target="watch", level="warning"))
    for item in watch.get("suspicions") or []:
        kind = item.get("kind") or ""
        if kind not in WATCH_STAGE:
            unmapped.add(kind)
        stage, member = WATCH_STAGE.get(kind, (5, "other"))
        if kind == "floor_fill" and (item.get("location") or {}).get("basis") == "beams":
            member = "slab"     # 上の階の床板の候補（梁で閉じた区画）は「床板」の順。1 階の床は「基礎梁」の順のまま
        options = {o.get("value"): o.get("label") for o in item.get("options") or []}
        recommended = item.get("recommended")
        rows.append(_row(stage, "watch", str(item.get("key")), item.get("title") or kind, member=member,
                         state=DONE if item.get("resolved") else OPEN,
                         # location は階・頁などの dict（文字ではない）。説明は問いの文だけを写す（2026-11-22 実画面で {} が出た）
                         detail=item.get("question") if isinstance(item.get("question"), str) else None,
                         recommended=options.get(recommended, recommended) if recommended else None,
                         target="watch", target_key=str(item.get("key")),
                         low_m2=item.get("low_m2"), high_m2=item.get("high_m2")))
    return rows


def _wall_rows(walls: dict | None) -> list[dict]:
    rows = (walls or {}).get("rows") or []
    # 壁の帯の読み直し待ちの図面があると、その図面の区間は出ない（0 行にもなる）。行を消さずに知らせる（黙って隠さない）
    pending = int(((walls or {}).get("summary") or {}).get("pending_drawings") or 0)
    if not rows and not pending:
        return []
    look = sum(1 for r in rows if r.get("state") in WALL_NEEDS_LOOK or r.get("differs"))
    recommended = sum(1 for r in rows if r.get("recommended") and not r.get("answer"))
    detail = f"区間 {len(rows)}・目が要る区間 {look}・推奨の答えのある未回答 {recommended}"
    if pending:
        detail += (f"。壁の帯の読み直しが要る図面 {pending} 件（読み直すまで、その図面の区間は出ません。"
                   "見落としの疑いの「図面の文字を読む」で読み直せます）")
    return [_row(5, "walls", "sections", "壁の区間の質問（腰壁・垂壁・全面）", member="wall",
                 state=OPEN if look or pending else DONE, detail=detail,
                 count=look, recommended=(f"軸組図の下書き {recommended} 区間" if recommended else None),
                 target="wall_questions")]


def _coverage_rows(coverage: dict | None) -> list[dict]:
    if not coverage or not coverage.get("required"):
        return []
    summary = coverage.get("summary") or {}
    unresolved = summary.get("unresolved_page_count")
    return [_row(3, "coverage", "pages", "頁ごとの確かめ（拾い漏れ・再掲・対象範囲）",
                 state=DONE if coverage.get("is_confirmed") else OPEN,
                 detail="・".join(coverage.get("issues") or []) or None,
                 count=unresolved, target="drawing_coverage")]


def _floor_rows(floors_without_height: list[str] | None) -> list[dict]:
    if not floors_without_height:
        return []
    names = "・".join(floors_without_height[:6]) + (f" ほか {len(floors_without_height) - 6} 階"
                                                    if len(floors_without_height) > 6 else "")
    return [_row(1, "floors", "story_height", f"階高が未設定の階 {len(floors_without_height)}",
                 detail=f"{names}。支保の高さの区分が決まりません（型枠の面積は変わりません）",
                 count=len(floors_without_height), target="floor_settings")]


def _approval_row(readiness: dict, approved: bool) -> dict:
    summary = readiness.get("summary") or {}
    blockers = ((readiness.get("calculation_scope") or {}).get("summary") or {}).get("blockers") or 0
    if approved:
        return _row(7, "approval", "approve", "承認と帳票", state=DONE, detail="承認済みです。内訳書を出力できます",
                    target="approval")
    if summary.get("can_approve"):
        return _row(7, "approval", "approve", "承認と帳票", state=OPEN,
                    detail="承認の前に止める項目はありません。前の段の質問を確かめてから承認してください",
                    target="approval")
    return _row(7, "approval", "approve", "承認と帳票", state=OPEN, count=blockers,
                detail=f"承認の前に解決が要る項目 {blockers} 件", target="approval", level="blocker")


def _zone_rows(zone: dict | None, approved: bool = False) -> list[dict]:
    """工区（施工の範囲・決定 24）。工区の決めごとがある現場だけで、段 1 の最初に聞く（範囲で拾う物が変わるため・
    「質問は最後」の例外）。行が無い現場（工区の図が無い）では聞かない"""
    if not zone:
        return []
    texts = zone.get("texts") or {}
    source = zone.get("source")       # AI が工区の図から読んだ仮の境の出どころ（人が答えるまで）
    if zone.get("errors") or not texts:
        detail = "・".join(zone.get("errors") or []) or None
        return [_row(1, "work_zone", "scope", "工区の決めごとが読めません（拾う範囲を決め直してください）",
                     detail="。".join(t for t in (source, detail) if t) or None, target="work_zone")]
    if approved and not zone.get("answered"):
        # 確定済みの案件は答えられない（画面は 409 で断る）。答えの要る問いに数えず、今の範囲を知らせる
        return [_row(1, "work_zone", "scope", "拾う工区（施工の範囲）", state=INFO,
                     detail=f"確定済みのため、今の範囲（{texts['selected']}）のままです", target="work_zone")]
    if zone.get("answered"):
        return [_row(1, "work_zone", "scope", "拾う工区（施工の範囲）", state=DONE,
                     detail=f"拾う範囲: {texts['selected']}・境をまたぐ部材: {texts['straddle']}",
                     target="work_zone")]
    return [_row(1, "work_zone", "scope", texts["question"],
                 detail="。".join(t for t in (source, "答えるまでは、今の値で合計を出しています（仮）。範囲の外の部材は"
                                              "合計に入れません") if t),
                 recommended=f"{texts['selected']}・境をまたぐ部材は{texts['straddle']}", target="work_zone")]


def _reading_row() -> dict:
    # 読取の確認は階ごとの画面にしか無い。全階を数える重さは未測定なので、件数は出さず画面への入口だけ置く
    return _row(5, "reading", "floors", "階ごとの読取の確認（読み忘れ・符号表に無い符号・同じ符号）",
                state=INFO, detail="件数はこの一覧では数えていません。階を選んで読取の確認の画面で見てください",
                target="reading_review")


def _sort_key(row: dict) -> tuple:
    high = row.get("high_m2")
    # 工区は段 1 の中でも最初（範囲が決まらないと、ほかの問いの数量の見込みが変わる）
    return (row["stage"], 0 if row["source"] == "work_zone" else 1,
            MEMBER_ORDER.get(row.get("member"), len(MEMBER_ORDER)),
            0 if row["state"] in (OPEN, DEFAULT) else 1,
            -(math.inf if high is None else high), row["title"], row["id"])


def build_question_list(readiness: dict, *, watch: dict | None = None, coverage: dict | None = None,
                        walls: dict | None = None, floors_without_height: list[str] | None = None,
                        explicit_settings: set[str] | None = None, approved: bool = False,
                        option_titles: dict | None = None, option_labels: dict | None = None,
                        failed_sources: list[dict] | None = None, work_zone: dict | None = None) -> dict[str, Any]:
    """各入口の結果から質問の一覧を作る。watch は見張りの全部の結果（推奨の答えの名前を使う）"""
    unmapped: set[str] = set()
    rows = (_zone_rows(work_zone, approved) + _settings_rows(readiness, explicit_settings or set(), option_titles or {}, option_labels or {})
            + _floor_rows(floors_without_height) + _readiness_rows(readiness)
            + _scope_rows(readiness.get("calculation_scope")) + _watch_rows(watch, unmapped)
            + _wall_rows(walls) + _coverage_rows(coverage) + [_reading_row(), _approval_row(readiness, approved)])
    rows.sort(key=_sort_key)
    open_states = (OPEN, DEFAULT)
    stages = [{"stage": stage, "title": title,
               "total": sum(1 for r in rows if r["stage"] == stage),
               "open": sum(1 for r in rows if r["stage"] == stage and r["state"] in open_states)}
              for stage, title in STAGES]
    opened = [r for r in rows if r["state"] in open_states]
    return {
        "version": VERSION,
        "stages": stages,
        "questions": rows,
        "summary": {"total": len(rows), "open": len(opened),
                    "open_without_recommended": sum(1 for r in opened if not r["recommended"]),
                    "first_open_stage": opened[0]["stage"] if opened else None},
        "unmapped_kinds": sorted(k for k in unmapped if k),
        "failed_sources": failed_sources or [],
    }
