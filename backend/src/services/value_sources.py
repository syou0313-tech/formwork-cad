"""部材の値の出どころを、値ごとに 1 本返す（読むだけ・2026-11-24・docs/plans/2026-11-24-evidence-and-materials.md の段 1）。

部材の 4 つの値（縦・横・高さ・天端の高さ）について、今ある記録（取込の読み・見張りの「直す」・壁の答え・読取確認・
操作の記録）だけから {組・図面・頁・位置・文字・決まり・人・日時} を返す。推測で埋めない。**根拠が正しいかは判定しない**
（辿る手がかりがあるかだけを見る）。数量・入力の列は書き換えない。

組（強い順。部材は 4 つの値のうち一番弱い組に入れる）
  stated  記載   … 図面・頁・位置・文字まで辿れる
  answer  答え   … 人の答え・理由つきの入力で、人と日時が残る
  partial 途中まで … 記載や記録に当たるが、元の値（寸法の文字・囲む梁・上の階の高さ・断面リストの位置）への参照が残らない
  default 既定   … 製品が「既定: …」の文で置き、既定と分かる
  weak    弱い   … 上のどれにも当たらない。**これを 0 にする**

値の契約の状態（2026-11-25・読取のハーネス 段 1 の (1)・services/value_contract.py）は、組とは別に持つ（組は根拠の強さ、状態は値の
種類）。出どころの無い値と、読めないまま 0 で置いた天端は「不明」。列の値は書き換えない（計算の入口で外すのは段 1 の (3)）。

気を付ける事（第 114・115 回に取り違えた所。docs/LESSONS.md 53）
- 天端が既定かどうかは level_source では決まらない（floor_top は「床基準で天端」というだけ）。plan_read の文を読む
- 弱い組は、既定より弱い。既定を一番弱いと数えると、弱い値を持つ部材が既定の側に隠れる
- 読みや断面リストの値との一致は、同じ項目どうしで見る（独立基礎の奥行 800 が、幅の読み「800（片側）」と偶然同じになる）
- 「読取確認: 原文」だけの備考は、画面のまとめた確認が自動で入れる（人の理由に数えない）。見張りが足した文も同じ
"""
from __future__ import annotations

from collections import Counter, defaultdict
from decimal import Decimal
import json
import math
from typing import Any, Iterable, Mapping
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.services.calculation_constants import HYBRID_B_TYPES
from src.services.reading import figure_values as _figures
from src.services.value_contract import STATE_LABELS, STATES, ContractValue, accept, readable_source
from src.services.watches.fixes import saved_fixes

# 強い順。部材の組は、値の組のうち一番後ろの物
GROUPS: tuple[tuple[str, str], ...] = (
    ("stated", "記載"), ("answer", "答え"), ("partial", "途中まで"), ("default", "既定"), ("weak", "弱い"),
)
GROUP_RANK = {code: index for index, (code, _label) in enumerate(GROUPS)}
KINDS: dict[str, tuple[str, str]] = {
    "reading": ("stated", "記載（位置まで）"),
    "reading_text": ("partial", "記載の文まで（位置が無い）"),
    "level_text": ("partial", "高さの注記の文まで（位置が無い）"),
    "schedule": ("partial", "断面リストの頁まで（位置が無い）"),
    "grid_span": ("partial", "通り芯の間（寸法の文字への参照が無い）"),
    "beam_bay": ("partial", "梁の区画（囲む梁への参照が無い）"),
    "storey_height": ("partial", "階の高さ（高さの出どころが無い）"),
    "watch_fix": ("answer", "見張りの答え"),
    "human_reason": ("answer", "人の入力（理由あり）"),
    "made_from_answer": ("answer", "答えから作った部材"),
    "default": ("default", "既定で置いた値"),
    "schedule_manual": ("weak", "断面リストの人の入力（人と日時の記録が無い）"),
    "box_only": ("weak", "部材の枠まで（どの文字から得たかが無い）"),
    "human_auto": ("weak", "人の入力（理由なし）"),
    "made_unrecorded": ("weak", "答えから作った部材（答えの記録が無い）"),
    "none": ("weak", "出どころなし"),
}
# 符号 → 値の契約の状態。出どころの無い値は「不明」（値は候補として残る）
KIND_STATES: dict[str, str] = {
    "reading": "stated", "reading_text": "stated", "level_text": "stated", "schedule": "stated",
    "grid_span": "derived", "beam_bay": "derived", "storey_height": "derived",
    "watch_fix": "answer", "human_reason": "answer", "made_from_answer": "answer", "schedule_manual": "answer",
    "human_auto": "answer", "made_unrecorded": "answer",
    "default": "default", "box_only": "unknown", "none": "unknown",
}
UNKNOWN_REASONS: dict[str, str] = {
    "empty": "値が入っていない", "placed_zero": "読めないまま 0 で置いている", "no_evidence": "値はあるが出どころが無い",
    "invalid": "値の形か範囲が契約に合わない",
}
DIMENSIONS = ("width", "depth", "height")
FIELDS = (*DIMENSIONS, "level")
FIELD_LABELS = {"width": "縦", "depth": "横", "height": "高さ・厚さ", "level": "天端の高さ"}
BEAM_TYPES = ("GIR", "BEM", "FGB")
SPAN_TYPES = (*BEAM_TYPES, "WAL")          # 通り芯の間から長さを決める種類（import_pipeline_service の梁と壁）
TOLERANCE = 0.0006                         # 0.6mm。取込の丸め（0.1mm）より大きく、図面の寸法の刻み（1mm）より小さい
_AUTO_NOTE_PREFIX = "読取確認:"
_AUTO_NOTE_SUFFIXES = ("見張りで直した）", "（見張りの答えで作った）")


def _dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def _same(a: Any, b: Any) -> bool:
    left, right = _number(a), _number(b)
    return left is not None and right is not None and abs(left - right) < TOLERANCE


def manual_note(review: Any) -> str:
    """読取確認の備考のうち、人が書いた分（画面が自動で入れる原文と、見張りが足した文を除く）"""
    raw = str(_dict(review).get("note") or "")
    parts = [part.strip() for part in raw.split(" ／ ")]
    return " ／ ".join(part for part in parts if part and not part.startswith(_AUTO_NOTE_PREFIX)
                       and not part.endswith(_AUTO_NOTE_SUFFIXES))


def top_of(member: Mapping[str, Any]) -> float | None:
    """天端の高さ（階の床から）。高さの無い部材は中心の高さ"""
    center = _number(member.get("pos_z"))
    return None if center is None else center + (_number(member.get("height")) or 0.0) / 2


class Records:
    """案件の記録を、部材ごとに引けるようにした物（人の操作・見張りの直し・壁の答え）"""

    def __init__(self, settings: Mapping[str, Any] | None = None, logs: Iterable[Mapping[str, Any]] = (),
                 users: Mapping[str, str] | None = None, drawings: Mapping[str, str] | None = None):
        source = dict(settings or {})
        self.users, self.drawings = dict(users or {}), dict(drawings or {})
        self.wall_answers = _dict(source.get("wall_answers"))
        # 図ごとの読みの値（通りの名前ごと・板 T-M0 の (2)）。部材の値の候補として並べるだけで、値は替えない
        self.figures = _figures.figure_values(source)
        self.fixed: dict[str, list[tuple[dict, dict]]] = defaultdict(list)
        self.created: dict[str, tuple[dict, dict]] = {}
        for record in saved_fixes(source):
            if record.get("undone_at"):
                continue
            for entry in record.get("members") or []:
                if isinstance(entry, dict):
                    self.fixed[str(entry.get("id"))].append((record, entry))
            for entry in record.get("created") or []:
                if isinstance(entry, dict):
                    self.created[str(entry.get("id"))] = (record, entry)
        # 取り消された操作は数えない（取り消しの行そのものは undone_log_id で元の行を指す）
        rows = list(logs)
        undone = {str(row["undone_log_id"]) for row in rows if row.get("undone_log_id")}
        self.logs: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
        for row in rows:
            if row.get("undone_log_id") or str(row.get("id")) in undone or not row.get("user_id"):
                continue
            self.logs[str(row.get("target_id"))].append(row)

    def person(self, user_id: Any, at: Any) -> dict[str, Any]:
        key = None if user_id is None else str(user_id)
        when = at.isoformat() if hasattr(at, "isoformat") else (str(at) if at else None)
        return {"user_id": key, "user_name": self.users.get(key) if key else None, "at": when}


def _source(kind: str, member: Mapping[str, Any], value: float | None, *, page: bool = True, **extra: Any) -> dict[str, Any]:
    group, label = KINDS[kind]
    found = {"value_m": value, "group": group, "kind": kind, "kind_label": label,
             "drawing_id": member.get("source_drawing_id") if page else None,
             "page": member.get("source_page") if page else None, "bbox": None, "text": None, "rule": None,
             "user_id": None, "user_name": None, "at": None, "note": None}
    found.update({key: item for key, item in extra.items() if item is not None})
    return found


def _human_change(member: Mapping[str, Any], records: Records, matches) -> Mapping[str, Any] | None:
    """今の値にした、人の一番新しい変更（前の値が違い、後の値が今の値と同じ操作）"""
    for row in reversed(records.logs.get(str(member["id"]), [])):
        if row.get("action_type") == "UPDATE" and matches(_dict(row.get("new"))) and not matches(_dict(row.get("old"))):
            return row
    return None


def _inserted(member: Mapping[str, Any], records: Records, matches) -> Mapping[str, Any] | None:
    for row in records.logs.get(str(member["id"]), []):
        if row.get("action_type") == "INSERT" and matches(_dict(row.get("new"))):
            return row
    return None


def _human(member: Mapping[str, Any], records: Records, row: Mapping[str, Any], value: float | None) -> dict[str, Any]:
    note = manual_note(_dict(member.get("properties")).get("input_review"))
    return _source("human_reason" if note else "human_auto", member, value,
                   rule="人が入れた値", note=note or None, **records.person(row.get("user_id"), row.get("created_at")))


def _fix_source(member: Mapping[str, Any], records: Records, record: dict, value: float | None,
                created: bool = False) -> dict[str, Any]:
    details = record.get("details") or []
    recorded = bool(record.get("by") and record.get("at"))
    kind = ("made_from_answer" if created else "watch_fix") if recorded else ("made_unrecorded" if created else "none")
    return _source(kind, member, value, rule=str(record.get("title") or "見張りの答え"),
                   text=str(details[0]) if details else None, **records.person(record.get("by"), record.get("at")))


def _fixed_dimension(member: Mapping[str, Any], records: Records, field: str, value: float) -> dict[str, Any] | None:
    for record, entry in reversed(records.fixed.get(str(member["id"]), [])):
        after = _dict(entry.get("after_dims")).get(field)
        if after is None and field == "height":
            after = entry.get("after_height")
        if _same(after, value):
            return _fix_source(member, records, record, value)
    return None


def _fixed_level(member: Mapping[str, Any], records: Records, top: float | None) -> dict[str, Any] | None:
    for record, entry in reversed(records.fixed.get(str(member["id"]), [])):
        before, after = _dict(entry.get("before")), _dict(entry.get("after"))
        if after.get("level_reference") != "top" or _same(before.get("level_value_m"), after.get("level_value_m")):
            continue      # 寸法だけを直した記録（天端は動かない）
        if _same(after.get("level_value_m"), top):
            return _fix_source(member, records, record, top)
    return None


def _made(member: Mapping[str, Any], records: Records, field: str, value: float | None) -> dict[str, Any] | None:
    """壁の答え・見張りの答えで作った部材の値（作った後に人が変えた値は None）"""
    properties = _dict(member.get("properties"))
    mark = _dict(properties.get("wall_answer"))
    if mark:
        answer = _dict(records.wall_answers.get(str(mark.get("key"))))
        recorded = bool(answer.get("by") and answer.get("at"))
        place = " ".join(str(answer[key]) for key in ("line", "start", "end") if answer.get(key))
        return _source("made_from_answer" if recorded else "made_unrecorded", member, value, page=False,
                       drawing_id=mark.get("drawing_id"),
                       rule="壁の質問の答えから作った壁", text=place or None, note=str(answer.get("reason") or "") or None,
                       **records.person(answer.get("by"), answer.get("at"))) | {"page": mark.get("page")}
    if not properties.get("watch_fill"):
        return None
    found = records.created.get(str(member["id"]))
    if found is None:
        return _source("made_unrecorded", member, value, rule="見張りの答えで作った部材")
    record, entry = found
    snapshot = _dict(entry.get("snapshot"))
    before = top_of(snapshot) if field == "level" else snapshot.get(field)
    return _fix_source(member, records, record, value, created=True) if _same(before, value) else None


def reading_fields(kind: str, field: str, direction: Any) -> tuple[str, ...]:
    """部材の値 1 つが、取込の読みのどの項目から来うるか（import_pipeline_service の入れ先と同じ）。

    梁は幅 b・せい D を読み、進む向きの軸に長さが入る（X 方向は縦、Y 方向は横）。幅はもう一方の軸に入る。
    """
    if kind in BEAM_TYPES:
        if field == "height":
            return ("height", "depth")
        span = {"X": "width", "Y": "depth"}.get(str(direction))
        return ("length_m", "width") if span is None else (("length_m",) if field == span else ("width",))
    if kind == "WAL" and field != "height":
        span = {"X": "width", "Y": "depth"}.get(str(direction))
        if span is None:
            return ("length_m", "width", "depth")
        return ("length_m", "width", "depth") if field == span else ("width", "depth")
    return (field,)


def _schedule_value(kind: str, field: str, direction: Any, listed: Mapping[str, Any]) -> tuple[Any, ...]:
    """断面リストの行の値のうち、部材のその項目に入る物（member_schedule_service._apply_section と同じ入れ先）"""
    if kind in ("SLB", "SLA"):
        return (listed.get("width"),) if field == "height" else ()
    span = {"X": "width", "Y": "depth"}.get(str(direction))
    if kind == "WAL":
        return (listed.get("width"),) if field != "height" and field != span else ()
    if kind in BEAM_TYPES:
        if field == "height":
            return (listed.get("depth"), listed.get("height"))
        return () if field == span else (listed.get("width"),)
    return (listed.get(field),)


def _read_dimension(member: Mapping[str, Any], ai: Mapping[str, Any], field: str, value: float) -> dict[str, Any]:
    """取込の値のままの寸法の出どころ"""
    kind = str(member.get("type"))
    evidence = _dict(ai.get("input_evidence"))
    plan = _dict(ai.get("plan_evidence"))
    placement = _dict(evidence.get("placement"))
    direction = placement.get("direction")
    names = reading_fields(kind, field, direction)
    readings = [item for item in evidence.get("field_readings") or [] if isinstance(item, dict)
                and item.get("field") in names and item.get("source_text") and _same(item.get("canonical_value"), value)]
    located = next((item for item in readings if item.get("bbox_2d")), None)
    if located is not None:
        return _source("reading", member, value, bbox=located["bbox_2d"], text=located["source_text"], rule="図面の寸法の記載")
    schedule = _dict(ai.get("schedule_evidence"))
    if any(_same(item, value) for item in _schedule_value(kind, field, direction, _dict(schedule.get("dimensions_m")))):
        scope = schedule.get("floor_scope")
        text_ = f"{schedule.get('symbol')}（{scope}）" if scope else str(schedule.get("symbol") or "")
        if schedule.get("is_manual"):
            return _source("schedule_manual", member, value, page=False, text=text_, rule="断面リストの行（人が入れた行）")
        return _source("schedule", member, value, page=False, text=text_, rule="断面リストの行の値") | {
            "page": schedule.get("source_page")}
    if readings:
        return _source("reading_text", member, value, text=readings[0]["source_text"], rule="図面の寸法の記載")
    if field == "height" and ai.get("height_source") == "floor_elevation":
        return _source("storey_height", member, value, page=False, rule="上の階の床の高さとの差")
    bay = _dict(plan.get("bay"))
    if kind in ("SLB", "SLA") and field != "height" and bay.get("source") == "beams":
        return _source("beam_bay", member, value, text=f"区画 {bay['region']}" if bay.get("region") is not None else None,
                       rule="梁で囲まれた区画の大きさ")
    span_axis = {"X": "width", "Y": "depth"}.get(str(direction))
    if kind in SPAN_TYPES and field == span_axis and placement.get("from_grid") and placement.get("to_grid"):
        return _source("grid_span", member, value, text=f"{placement['from_grid']}〜{placement['to_grid']}",
                       rule="通り芯の間の長さ", note=placement.get("source_text"))
    if member.get("source_bbox"):
        return _source("box_only", member, value, bbox=member.get("source_bbox"), text=evidence.get("source_text"))
    return _source("none", member, value)


def _dimension(member: Mapping[str, Any], records: Records, ai: Mapping[str, Any], field: str, value: float) -> dict[str, Any]:
    if value <= 0:
        return _source("none", member, value, rule="値が入っていない")
    if ai and _same(value, _dict(ai.get("derived")).get(field)):
        return _read_dimension(member, ai, field, value)
    found = _fixed_dimension(member, records, field, value)
    if found is not None:
        return found

    def matches(snapshot: Mapping[str, Any]) -> bool:
        return _same(snapshot.get(field), value)

    return _entered(member, records, field, value, matches, bool(ai))


def _entered(member, records: Records, field: str, value: float | None, matches, read: bool) -> dict[str, Any]:
    """取込の値でない値（人の変更・答えから作った部材・人が足した部材）の出どころ"""
    changed = _human_change(member, records, matches)
    if changed is not None:
        return _human(member, records, changed, value)
    if not read:
        made = _made(member, records, field, value)
        if made is not None:
            return made
        inserted = _inserted(member, records, matches)
        if inserted is not None:
            return _human(member, records, inserted, value)
        if member.get("source_bbox"):
            return _source("box_only", member, value, bbox=member.get("source_bbox"))
    dxf = _dict(_dict(member.get("properties")).get("dxf_import"))
    return _source("none", member, value, rule="DXF の取込（図面の記録が無い）" if dxf else None)


def _level(member: Mapping[str, Any], records: Records, ai: Mapping[str, Any]) -> dict[str, Any]:
    top = top_of(member)
    if top is None:
        return _source("none", member, None, rule="高さの位置が入っていない")
    found = _fixed_level(member, records, top)
    if found is not None:
        return found
    derived = _dict(ai.get("derived"))
    source = ai.get("level_source")
    if ai and source != "unresolved" and (_same(member.get("pos_z"), derived.get("pos_z"))
                                          or _same(top, top_of(derived))):
        stated = str(_dict(_dict(ai.get("plan_evidence")).get("level")).get("source_text") or "").strip()
        if stated.startswith("既定"):
            return _source("default", member, top, page=False, text=stated, rule="製品の既定")
        if not stated and source == "basis_candidate_top":
            stated = str(_dict(ai.get("plan_evidence")).get("source_text") or "").strip()
        if stated:
            return _source("level_text", member, top, text=stated, rule="図面の高さの注記")
        return _source("none", member, top)

    def matches(snapshot: Mapping[str, Any]) -> bool:
        return _same(top_of(snapshot), top)

    entered = _entered(member, records, "level", top, matches, bool(ai))
    review = _dict(_dict(member.get("properties")).get("input_review"))
    if entered["kind"] in ("none", "box_only") and review.get("level_reference") in ("top", "bottom", "center") \
            and _number(review.get("level_value_m")) is not None:
        # 中心の高さは動いていないが、読取確認で人が高さの基準を入れた（取込が高さを決められなかった部材）
        value = float(review["level_value_m"])
        half = (_number(member.get("height")) or 0.0) / 2
        adopted = {"top": value, "center": value + half, "bottom": value + 2 * half}[review["level_reference"]]
        confirmed = _dict(_dict(member.get("properties")).get("input_confirmation"))
        if _same(adopted, top):
            return _human(member, records, {"user_id": confirmed.get("user_id"), "created_at": confirmed.get("confirmed_at")}, top)
    return entered


_READ_KEYS = ("derived", "level_source", "height_source", "schedule_evidence", "plan_evidence")


def was_read(ai: Any) -> bool:
    """図面から読んだ部材か（取込の読みの記録がある）。値だけで入れた部材（人・道具が数字を入れた部材）の 0 は、
    「読めないまま置いた 0」ではない（2026-11-28・W4 の (3)。ai_extracted が {} でも ai_view は鍵だけの形を返すので、中身で見る）"""
    ai = _dict(ai)
    return any(ai.get(key) not in (None, "", {}, []) for key in _READ_KEYS) or any(
        item not in (None, "", {}, []) for item in _dict(ai.get("input_evidence")).values())


def _unknown_reason(member: Mapping[str, Any], ai: Mapping[str, Any], field: str, item: Mapping[str, Any]) -> str | None:
    """不明の理由（不明でなければ None）"""
    if KIND_STATES[item["kind"]] != "unknown":
        return None
    if item["value_m"] is None or (field != "level" and item["value_m"] <= 0):
        return "empty"
    if (field == "level" and _number(member.get("pos_z")) == 0 and ai.get("level_source") in (None, "unresolved")
            and was_read(ai)):
        return "placed_zero"       # 読取の検査「天端が読めていません」（reading_checks）と同じ見分け
    return "no_evidence"


def _words(value: Any) -> str | None:
    return None if value is None else str(value)


def contract_of(member: Mapping[str, Any], field: str, item: Mapping[str, Any]) -> ContractValue:
    """出どころの 1 行を、値の契約の形にする（契約より前の記録なので、欠けた根拠は gaps に残して受ける）"""
    reason = _unknown_reason(member, _dict(member.get("ai")), field, item)
    box = item.get("bbox")
    if isinstance(box, (list, tuple)) and len(box) == 4:
        box = dict(zip(("left", "top", "right", "bottom"), box), space="page_ratio")
    shared = {"field": field, "unit": "m", "rule": _words(item.get("rule")),
              # 古い記録の壊れた枠・頁は、値を落とさずに「欠け」とする
              "source": readable_source({"drawing_id": _words(item.get("drawing_id")), "page": item.get("page"), "box": box or None,
                                         "text": str(item["text"])[:1024] if item.get("text") else None}),
              **({"reference": "top", "datum": "floor"} if field == "level" else {})}
    if reason:
        # 読めないまま置いた 0 は読みではないので、候補にもしない
        held = [{"value": item["value_m"], "note": item.get("kind_label")}] if reason == "no_evidence" else []
        return accept({**shared, "state": "unknown", "reasons": [UNKNOWN_REASONS[reason]], "candidates": held}, strict=False)
    state = KIND_STATES[item["kind"]]
    more: dict[str, Any] = {}
    if state == "derived":
        more["derived_from"] = ([{"name": str(item.get("rule") or item["kind_label"])[:256], "text": str(item["text"])[:1024]}]
                                if item.get("text") else [])
    elif state == "answer":
        more.update(answered_by=_words(item.get("user_id")), answered_at=_words(item.get("at")))
    elif state == "default":
        more["default_name"] = _words(item.get("text"))
    return accept({**shared, "state": state, "value": item["value_m"], **more}, strict=False)


def member_sources(member: Mapping[str, Any], records: Records) -> dict[str, dict[str, Any]]:
    """部材 1 つの、値ごとの出どころ（値の無い項目は入れない。天端は必ず入れる）"""
    ai = _dict(member.get("ai"))
    found: dict[str, dict[str, Any]] = {}
    for field in DIMENSIONS:
        value = _number(member.get(field))
        if value is not None:
            found[field] = _dimension(member, records, ai, field, value)
    found["level"] = _level(member, records, ai)
    for field, item in found.items():
        item["drawing_name"] = records.drawings.get(str(item["drawing_id"])) if item.get("drawing_id") else None
        contract = contract_of(member, field, item)
        item.update(state=contract.state, state_label=STATE_LABELS[contract.state], gaps=contract.gaps,
                    state_notes=contract.reasons,
                    state_reason=_unknown_reason(member, ai, field, item) or (None if contract.known else "invalid"))
        linked = _figures.link(member, field, item.get("value_m"), records.figures) if records.figures else None
        if linked is not None:
            # 同じ通りの図ごとの読みの値（出どころつきの候補）。階まで合う導出の値が違えば disagrees（次のまとまりで確かめへ）
            item.update(figure_values=linked["values"], figure_disagrees=linked["disagrees"])
    return found


def _zero_top_view(member: Any) -> dict[str, Any] | None:
    """天端を読めないまま 0 で置いた候補（操作の記録を見る前の判定）なら、出どころの判定に渡す形。違えば None"""
    def get(key: str) -> Any:
        return member.get(key) if isinstance(member, Mapping) else getattr(member, key, None)
    if get("is_locked") or get("is_locked_by_approval"):
        return None
    view = member_view(member)
    ai = _dict(view["ai"])
    if _number(view.get("pos_z")) == 0 and ai.get("level_source") in (None, "unresolved") and was_read(ai):
        return view
    return None


def left_at_zero_now(member: Any) -> bool:
    """今も天端が読めないまま 0 か（DB を読まない・積算準備の案内が、要再計算の間に使う。人が 0 に直した操作の記録は見ない）"""
    view = _zero_top_view(member)
    return view is not None and _unknown_reason(view, _dict(view["ai"]), "level", _level(view, Records(), _dict(view["ai"]))) == "placed_zero"


async def placed_zero_tops(db: AsyncSession, project_id: UUID, settings: Mapping[str, Any] | None,
                           members: Iterable[Any]) -> set[str]:
    """計算の入口（2026-11-28・読取のハーネスの段 1 の (3)）: 天端を読めないまま 0 で置いた部材の番号。

    判定は上の出どころ（_level と _unknown_reason の placed_zero）と同じ。人が数量を固定した部材（手動・承認の凍結）は、
    人の答えとして外さない。候補（0 の天端・図面から読んだ部材・高さの読みが無い）が無ければ DB を読まない。
    人が天端を 0 に直した操作の記録・見張りの直しがあれば、人の答えとして外さない（操作の記録は候補の部材だけ読む）
    """
    candidates = {str(view["id"]): view for view in map(_zero_top_view, members) if view is not None}
    if not candidates:
        return set()
    params = {"pid": project_id, "ids": [UUID(key) for key in candidates]}
    records = Records(settings, [_plain(row, ("old", "new")) for row in (await db.execute(_LOGS_SQL, params)).mappings()])
    found = set()
    for key, view in candidates.items():
        item = _level(view, records, _dict(view["ai"]))
        if _unknown_reason(view, _dict(view["ai"]), "level", item) == "placed_zero":
            found.add(key)
    return found


# 位置を読めないまま仮に置いた部材（2026-11-28・優先表 順 0 の ②・取込の印は import_reading_adoption.unplaced_mark）
_PLAN_AXES = {"x": ("relative_x", "pos_x"), "y": ("relative_y", "pos_y")}


def _unplaced_axes(member: Any) -> tuple[dict[str, Any], list[str]]:
    """取込が位置を読めなかった向きのうち、今も相対の位置が無い向き（凍結・アンカー・削除の部材は無し）"""
    def get(key: str) -> Any:
        return member.get(key) if isinstance(member, Mapping) else getattr(member, key, None)
    if get("is_anchor") or get("is_locked") or get("is_locked_by_approval") or get("is_deleted"):
        return {}, []
    mark = _dict(_dict(get("ai_extracted")).get("position_unresolved"))
    axes = [axis for axis in mark.get("axes") or [] if axis in _PLAN_AXES and _number(get(_PLAN_AXES[axis][0])) is None]
    return mark, axes


def unplaced_now(member: Any) -> bool:
    """今も仮の位置のままか（DB を読まない・積算準備の案内が、要再計算の間に使う）。読めなかった向きのどれかが、
    取込が仮に置いた位置のままなら True（人が動かした操作の記録は見ない。動いていれば外さない側）"""
    mark, axes = _unplaced_axes(member)
    get = member.get if isinstance(member, Mapping) else (lambda key: getattr(member, key, None))
    return any(_same(get(_PLAN_AXES[axis][1]), mark.get(_PLAN_AXES[axis][1])) for axis in axes)


async def unplaced_positions(db: AsyncSession, project_id: UUID, settings: Mapping[str, Any] | None,
                             members: Iterable[Any]) -> set[str]:
    """計算の入口（2026-11-28・優先表 順 0 の ②）: 位置を読めないまま仮に置いた部材の番号。

    取込の印（読めなかった向き）があり、その向きの相対の位置が今も無く、人がその向きに部材を動かした操作（取り消して
    いない UPDATE で、前と後の位置が違う）も無い部材。読めなかった向きを全部動かすまで外す。仮の位置と今の位置の
    一致では見ない（取込の階の位置合わせ〈floor_origin_alignment〉が仮の位置ごと平行に動かす。人の操作ではない）。
    人が数量を固定した部材（手動・承認の凍結）は外さない。候補が無ければ DB を読まない
    """
    candidates = {}
    for member in members:
        _mark, axes = _unplaced_axes(member)
        if axes:
            key = member.get("id") if isinstance(member, Mapping) else getattr(member, "id", None)
            candidates[str(key)] = axes
    if not candidates:
        return set()
    params = {"pid": project_id, "ids": [UUID(key) for key in candidates]}
    records = Records(settings, [_plain(row, ("old", "new")) for row in (await db.execute(_LOGS_SQL, params)).mappings()])

    def moved(key: str, field: str) -> bool:
        return any(row.get("action_type") == "UPDATE" and _number(_dict(row.get("new")).get(field)) is not None
                   and not _same(_dict(row.get("new")).get(field), _dict(row.get("old")).get(field))
                   for row in records.logs.get(key, []))

    return {key for key, axes in candidates.items()
            if not all(moved(key, _PLAN_AXES[axis][1]) for axis in axes)}


def weakest(sources: Mapping[str, Mapping[str, Any]]) -> str:
    """部材の組＝値の組のうち一番弱い物"""
    return max((item["group"] for item in sources.values()), key=GROUP_RANK.__getitem__, default="weak")


def adopted_area(member: Mapping[str, Any]) -> float | None:
    """採用の面積（calculation_service・quantity_read_service と同じ規則）"""
    if not member.get("is_locked") and member.get("type") in HYBRID_B_TYPES and member.get("formwork_area_sfcgal") is not None:
        return _number(member["formwork_area_sfcgal"])
    return _number(member.get("formwork_area"))


_VIEW_PROPERTIES = ("input_review", "input_confirmation", "wall_answer", "watch_fill", "dxf_import")


def ai_view(ai_extracted: Any) -> dict[str, Any] | None:
    """ai_extracted のうち判定に使う所（下の _MEMBERS_SQL の ai と同じ形。取込の時に DB を経ずに使う）。

    無い（None）は SQL の NULL と同じ None。dict でない値（配列・文字）は、SQL と同じく中身の無い形にする
    """
    if ai_extracted is None:
        return None
    ai_extracted = _dict(ai_extracted)
    evidence = _dict(ai_extracted.get("input_evidence"))
    return {"derived": ai_extracted.get("derived"), "level_source": ai_extracted.get("level_source"),
            "height_source": ai_extracted.get("height_source"), "schedule_evidence": ai_extracted.get("schedule_evidence"),
            "plan_evidence": _dict(ai_extracted.get("plan_read")).get("input_evidence"),
            "input_evidence": {key: evidence.get(key) for key in ("field_readings", "placement", "source_text")}}


def member_view(member: Any) -> dict[str, Any]:
    """部材（ORM か dict）を、_MEMBERS_SQL の 1 行と同じ形にする"""
    def get(key: str) -> Any:
        return member.get(key) if isinstance(member, Mapping) else getattr(member, key, None)

    properties = _dict(get("properties"))
    return {"id": None if get("id") is None else str(get("id")), "type": get("type"), "name": get("name"),
            **{key: get(key) for key in ("width", "depth", "height", "pos_z", "source_page", "source_bbox")},
            "source_drawing_id": None if get("source_drawing_id") is None else str(get("source_drawing_id")),
            "properties": {key: properties.get(key) for key in _VIEW_PROPERTIES}, "ai": ai_view(get("ai_extracted"))}


# ai_extracted は大きい（図面の文字の候補を含む）ので、判定に使う所だけを取る
_MEMBERS_SQL = text("""
    SELECT m.id::text AS id, m.floor_id::text AS floor_id, f.name AS floor_name, m.type, m.name,
           m.width, m.depth, m.height, m.pos_z, m.is_locked, m.formwork_area, m.formwork_area_sfcgal,
           m.source_drawing_id::text AS source_drawing_id, m.source_page, m.source_bbox,
           jsonb_build_object('input_review', m.properties -> 'input_review',
                              'input_confirmation', m.properties -> 'input_confirmation',
                              'wall_answer', m.properties -> 'wall_answer', 'watch_fill', m.properties -> 'watch_fill',
                              'dxf_import', m.properties -> 'dxf_import') AS properties,
           CASE WHEN m.ai_extracted IS NOT NULL THEN jsonb_build_object(
               'derived', m.ai_extracted -> 'derived', 'level_source', m.ai_extracted -> 'level_source',
               'height_source', m.ai_extracted -> 'height_source',
               'schedule_evidence', m.ai_extracted -> 'schedule_evidence',
               'plan_evidence', m.ai_extracted #> '{plan_read,input_evidence}',
               'input_evidence', jsonb_build_object(
                   'field_readings', m.ai_extracted #> '{input_evidence,field_readings}',
                   'placement', m.ai_extracted #> '{input_evidence,placement}',
                   'source_text', m.ai_extracted #> '{input_evidence,source_text}')) END AS ai
    FROM members m JOIN floors f ON f.id = m.floor_id
    WHERE f.project_id = :pid AND COALESCE(m.is_deleted, false) = false
      AND (CAST(:ids AS uuid[]) IS NULL OR m.id = ANY(CAST(:ids AS uuid[])))
    ORDER BY f.elevation, m.type, m.name, m.id
""")
_LOGS_SQL = text("""
    SELECT id::text AS id, target_id::text AS target_id, action_type, user_id::text AS user_id, created_at,
           undone_log_id::text AS undone_log_id,
           jsonb_build_object('width', old_value -> 'width', 'depth', old_value -> 'depth', 'height', old_value -> 'height',
                              'pos_z', old_value -> 'pos_z', 'pos_x', old_value -> 'pos_x',
                              'pos_y', old_value -> 'pos_y') AS old,
           jsonb_build_object('width', new_value -> 'width', 'depth', new_value -> 'depth', 'height', new_value -> 'height',
                              'pos_z', new_value -> 'pos_z', 'pos_x', new_value -> 'pos_x',
                              'pos_y', new_value -> 'pos_y') AS new
    FROM operation_logs
    WHERE project_id = :pid AND target_table = 'members'
      AND (CAST(:ids AS uuid[]) IS NULL OR target_id = ANY(CAST(:ids AS uuid[])))
    ORDER BY seq
""")
_USERS_SQL = text("""
    SELECT u.id, u.full_name FROM users u JOIN projects p ON p.organization_id = u.organization_id WHERE p.id = :pid
""")
_DRAWINGS_SQL = text("SELECT id, filename FROM drawings WHERE project_id = :pid")


def _plain(row: Mapping[str, Any], columns: tuple[str, ...]) -> dict[str, Any]:
    """生の SQL の JSONB は、接続の設定により文字のまま来る"""
    found = dict(row)
    for column in columns:
        if isinstance(found.get(column), str):
            found[column] = json.loads(found[column])
    return found


async def load_rows(db: AsyncSession, project_id: UUID, settings: Mapping[str, Any] | None,
                    member_ids: list[UUID] | None = None) -> list[dict[str, Any]]:
    """案件（または選んだ部材）の、部材ごとの出どころ"""
    params = {"pid": project_id, "ids": None if member_ids is None else list(member_ids)}
    members = [_plain(row, ("source_bbox", "properties", "ai"))
               for row in (await db.execute(_MEMBERS_SQL, params)).mappings()]
    logs = [_plain(row, ("old", "new")) for row in (await db.execute(_LOGS_SQL, params)).mappings()]
    users = {str(row.id): row.full_name for row in await db.execute(_USERS_SQL, {"pid": project_id})}
    drawings = {str(row.id): row.filename for row in await db.execute(_DRAWINGS_SQL, {"pid": project_id})}
    records = Records(settings, logs, users, drawings)
    rows = []
    for member in members:
        sources = member_sources(member, records)
        confirmed = _dict(_dict(member.get("properties")).get("input_confirmation"))
        rows.append({"id": member["id"], "name": member["name"], "type": member["type"], "floor_id": member["floor_id"],
                     "floor_name": member["floor_name"], "area_m2": adopted_area(member), "group": weakest(sources),
                     "confirmed": records.person(confirmed.get("user_id"), confirmed.get("confirmed_at")) if confirmed else None,
                     "sources": sources})
    return rows


def summarize(rows: list[Mapping[str, Any]], weak_limit: int | None = None) -> dict[str, Any]:
    """組ごとの部材の数と㎡・値ごとの出どころの数・弱い部材の一覧（面積の大きい順）"""
    def area(row: Mapping[str, Any]) -> Decimal:
        return Decimal(str(row["area_m2"])) if row["area_m2"] is not None else Decimal(0)

    count: Counter = Counter()
    amount: dict[str, Decimal] = defaultdict(Decimal)
    values: dict[str, Counter] = {field: Counter() for field in FIELDS}
    states: dict[str, Counter] = {field: Counter() for field in FIELDS}
    reasons: Counter = Counter()
    unknown = [row for row in rows if any(item["state"] == "unknown" for item in row["sources"].values())]
    for row in rows:
        count[row["group"]] += 1
        amount[row["group"]] += area(row)
        for field, item in row["sources"].items():
            values[field][item["kind"]] += 1
            states[field][item["state"]] += 1
            reasons[item["state_reason"] or ""] += 1
    total = sum(amount.values(), Decimal(0))
    weak = sorted((row for row in rows if row["group"] == "weak"), key=lambda row: (-area(row), str(row["id"])))
    listed = weak if weak_limit is None else weak[:weak_limit]
    cent = Decimal("0.01")
    return {
        "members": len(rows), "area_m2": float(total.quantize(cent)),
        "without_quantity": sum(row["area_m2"] is None for row in rows),
        "groups": [{"group": code, "label": label, "members": count[code], "area_m2": float(amount[code].quantize(cent)),
                    "percent": float((amount[code] * 100 / total).quantize(Decimal("0.1"))) if total else 0.0}
                   for code, label in GROUPS],
        "values": [{"kind": kind, "label": label, "group": group, **{field: values[field][kind] for field in FIELDS}}
                   for kind, (group, label) in KINDS.items()],
        "states": [{"state": code, "label": label, **{field: states[field][code] for field in FIELDS}} for code, label in STATES],
        "unknown": {"members": len(unknown), "area_m2": float(sum(map(area, unknown), Decimal(0)).quantize(cent)),
                    "values": sum(states[field]["unknown"] for field in FIELDS),
                    "reasons": [{"reason": code, "label": label, "values": reasons[code]}
                                for code, label in UNKNOWN_REASONS.items()]},
        "weak": {"members": len(weak), "area_m2": float(amount["weak"].quantize(cent)), "truncated": len(listed) < len(weak),
                 "rows": [{"id": row["id"], "name": row["name"], "type": row["type"], "floor_id": row["floor_id"],
                           "floor_name": row["floor_name"], "area_m2": row["area_m2"],
                           "fields": [{"field": field, "label": FIELD_LABELS[field], "kind": item["kind"],
                                       "kind_label": item["kind_label"]}
                                      for field, item in row["sources"].items() if item["group"] == "weak"]}
                          for row in listed]},
    }
