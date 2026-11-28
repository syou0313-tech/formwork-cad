"""拾いこぼしの見張り（2026-11-19 23:xx 翔さん決定「拾いこぼしを無くす」の 2・自走ループ 第 25 回）。

型枠の計算に要る数字（拾う物の一覧 `docs/PICKUP_LIST.md` の `P-` の番号）を、部材ごとに
「図面から読んだ（read）／人が答えた・入れた（answer）／既定値で埋めた（default）／不明（missing）」のどれかに分けて数え、
既定と不明を部位 × 階で示す。読み飛ばした頁は役割ごとの枚数で示す。

- 新しい判定は作らない。取込が部材ごとに残す印（`input_evidence.unresolved_fields` の `level.assumed`・`level.special`・
  入力の確認と同じ読み方）、部材の寸法の値、人の確認（`properties.input_review.level_value_m`）、壁の答えから作った印
  （`properties.wall_answer`）、壁の答えから作れなかった区間の記録（`wall_answer_asks`）、頁の役割（保存した仕分け
  `page_roles`・無ければ図面の文字の記録の図名を `classify_title` で）だけを数える。
- 伏図の読みが残す寸法の印（`width`・`depth`・`height`・`dimensions.basis`）は、断面リストで埋まった後も残る
  （岐阜では読んだ部材の全部に残る）。寸法は印でなく値で見る（値が無い・0 以下なら不明）。
- 「その数字に頼る型枠」は、既定・不明の数字を持つ部材の採用値の合計（不足の見込みではない）。寸法が不明の部材は
  数量が決まらないので足さない（保存値は前の計算の残りで、帳票も数えない）。壁の答えから作れなかった
  区間の見込みの上限は、`wall_answer_asks` の見込み（両端の通りの間の長さ × 階の高さ × 2 面）をそのまま使う。
- 数量の列は書き換えない。疑い（質問）は作らず、見張りの合計（不足の見込み）にも足さない。既定の高さは入力の確認が
  部材ごとに聞き、作れなかった壁の区間は見張り `wall_answer_asks` が聞くので、ここで聞くと二重になる。
"""
from __future__ import annotations

from collections import Counter
from graphlib import TopologicalSorter
from typing import Any, Mapping, NamedTuple

from src.services.reading.page_ledger import ARCHITECTURAL_ROLE, READ_ROLES, ROLE_LABELS  # noqa: F401  取込が部材を読む頁の役割・役割の言葉（台帳が持つ）

from .core import amount_number
from .wall_answer_asks import STALE as WALL_ASK_STALE
from .wall_answer_asks import saved_record as saved_wall_asks

KIND = "pickup"
LABEL = "拾いこぼし（拾う物の一覧）"
READ, ANSWER, DEFAULT, MISSING = "read", "answer", "default", "missing"
STATE_LABELS = {READ: "図面から読んだ", ANSWER: "人が答えた・入れた", DEFAULT: "既定値で埋めた", MISSING: "不明"}

# 載る図の種類（拾う物の一覧の「載る所」を機械で読める形にした鍵）→ 言葉・頁の行き先の台帳の役割・意匠図の種類。
# 役割の無い物（図枠は全部の頁・設備図と元請の範囲図は構造図一式の外）は None
DRAWING_KINDS: dict[str, tuple[str, str | None, str | None]] = {
    "plan": ("伏図", "FLOOR_PLAN", None),
    "schedule": ("断面リスト", "SCHEDULE", None),
    "column_key": ("柱の符号の図", "COLUMN_KEY", None),
    "framing": ("軸組図", "SECTION", None),
    "section": ("断面図", "SECTION", None),
    "detail": ("詳細図", "DETAIL", None),
    "notes": ("特記・標準図", "COVER_OR_NOTES", None),
    "sleeve": ("スリーブ図", "OTHER", None),
    "wall_section": ("矩計図・断面詳細", ARCHITECTURAL_ROLE, "wall_section"),
    "plan_detail": ("平面詳細図", ARCHITECTURAL_ROLE, "plan_detail"),
    "elevation": ("立面図", ARCHITECTURAL_ROLE, "elevation"),
    "fittings": ("建具表", ARCHITECTURAL_ROLE, "fittings"),
    "finish": ("仕上表", ARCHITECTURAL_ROLE, "finish_schedule"),
    "stair_detail": ("階段詳細図", ARCHITECTURAL_ROLE, "stair_detail"),
    "title_block": ("図枠", None, None),
    "equipment": ("設備図", None, None),
    "range": ("元請の範囲図", None, None),
}


class PickupRow(NamedTuple):
    """拾う物の一覧の 1 行。drawings: 載る図の種類（`DRAWING_KINDS` の鍵・主な物から）。needs: 前提の値＝この値を決める前に
    分かっている必要がある行の番号（直接の物だけ。たどると輪が無く、案件全体の行 P-L に着く・試験で見る）"""
    title: str
    drawings: tuple[str, ...]
    needs: tuple[str, ...]


# 拾う物の一覧（正本はこの定数。`docs/PICKUP_LIST.md` は人が読む写しで、試験でずれを見る）。番号は使い回さない。
# 載る図の種類と前提の値は積算士の判断（出典は `docs/PICKUP_LIST.md` の第 5 節・2026-11-29 板 T-E0 の (6)）
ROWS: dict[str, PickupRow] = {
    "P-F1": PickupRow("平面の位置（通り芯からの寄り）", ("plan",), ("P-L2",)),
    "P-F2": PickupRow("平面の大きさ（幅×奥行）", ("schedule", "plan"), ("P-L4",)),
    "P-F3": PickupRow("高さ（成）", ("schedule", "plan"), ("P-L4",)),
    "P-F4": PickupRow("天端・下端の高さ（基礎の天端 GL±・1FL−）", ("schedule", "plan", "framing", "section"), ("P-L1", "P-F3")),
    "P-F5": PickupRow("斜面（ハンチ）の有無と寸法", ("schedule", "detail"), ("P-F2", "P-F3")),
    "P-G1": PickupRow("平面の位置・長さ（通り芯の上か寄り）", ("plan",), ("P-F1", "P-F2", "P-C1", "P-C2")),
    "P-G2": PickupRow("幅 b・せい D", ("schedule", "plan"), ("P-L4",)),
    "P-G3": PickupRow("天端の高さ（1FL−400 など）", ("plan", "framing", "section"), ("P-L1",)),
    "P-G4": PickupRow("底盤（耐圧盤）の範囲・厚さ・天端", ("plan", "schedule"), ("P-G1", "P-G2", "P-L1")),
    "P-C1": PickupRow("平面の位置", ("plan", "column_key"), ("P-L2",)),
    "P-C2": PickupRow("幅 b×せい D（円柱は径）", ("schedule",), ("P-L4",)),
    "P-C3": PickupRow("下端（最下階は基礎梁の上面、基礎柱は独立基礎の上面）", ("plan", "framing"), ("P-F4", "P-G3", "P-G4")),
    "P-C4": PickupRow("上端（直上階の床板の上面）", ("plan", "section"), ("P-S3",)),
    "P-B1": PickupRow("平面の位置・長さ（芯と寄り）", ("plan",), ("P-C1", "P-C2")),
    "P-B2": PickupRow("幅 b・せい D", ("schedule",), ("P-L4",)),
    "P-B3": PickupRow("天端の高さ（FL−、括弧の符号、小梁は床板の下端）", ("plan", "framing"), ("P-S2", "P-S3")),
    "P-B4": PickupRow("片持ちの先の形・長さ", ("plan", "detail"), ("P-B1", "P-B2")),
    "P-S1": PickupRow("区画の範囲（梁で囲まれた区画・吹抜け）", ("plan",), ("P-B1", "P-B2", "P-G1", "P-G2")),
    "P-S2": PickupRow("厚さ t", ("schedule", "plan"), ("P-L4",)),
    "P-S3": PickupRow("天端の高さ（段差・下がり）", ("plan", "section"), ("P-S1", "P-L1")),
    "P-S4": PickupRow("型枠の区分（デッキ・断熱兼用・打放）", ("range", "notes", "finish", "wall_section", "elevation"), ("P-S1",)),
    "P-W1": PickupRow("平面の位置・長さ（通り芯の区間・柱の面から柱の面まで）", ("plan", "framing"), ("P-C1", "P-C2")),
    "P-W2": PickupRow("厚さ t", ("schedule", "plan"), ("P-L4",)),
    "P-W3": PickupRow("種類（全高／腰壁／垂壁／腰壁＋垂壁）", ("framing", "plan", "wall_section", "elevation"), ("P-W1",)),
    "P-W4": PickupRow("下端（下の部材の天端＝床板・梁・基礎梁）", ("framing", "section"), ("P-W1", "P-B3", "P-G3", "P-G4", "P-F4")),
    "P-W5": PickupRow("上端（上の部材の下端＝梁・床板）", ("framing", "section"), ("P-W1", "P-B3")),
    "P-W6": PickupRow("腰壁の高さ（FL から・下の部材の天端から）", ("framing", "wall_section", "elevation"), ("P-W3", "P-W4")),
    "P-W7": PickupRow("垂壁の高さ（上端から）", ("framing", "wall_section", "plan"), ("P-W3", "P-W5")),
    "P-W8": PickupRow("地上の壁（意匠の壁・パラペット・立上り）", ("plan_detail", "wall_section", "elevation", "stair_detail", "framing"), ("P-W1", "P-L1")),
    "P-O1": PickupRow("開口の位置（壁の中の横の位置・下端の高さ）", ("framing", "elevation", "plan_detail"), ("P-W4", "P-W5")),
    "P-O2": PickupRow("開口の幅・高さ（建具の内法）", ("fittings", "framing", "elevation"), ("P-O1",)),
    "P-O3": PickupRow("開口の種類（窓・扉・設備の孔）", ("fittings", "equipment"), ("P-O1",)),
    "P-O4": PickupRow("梁の貫通孔（スリーブ）", ("sleeve",), ("P-B1",)),
    "P-L1": PickupRow("階の高さ（各 FL）", ("plan", "section", "framing", "wall_section"), ()),
    "P-L2": PickupRow("階ごとの図面の原点のずれ", ("plan",), ("P-L3",)),
    "P-L3": PickupRow("縮尺", ("title_block",), ()),
    "P-L4": PickupRow("構造の種類（RC・S・SRC・壁式）", ("notes", "schedule", "plan"), ()),
}


def prerequisite_order() -> list[str]:
    """前提の値の順（前提が先）。輪があれば graphlib.CycleError"""
    return list(TopologicalSorter({code: row.needs for code, row in ROWS.items()}).static_order())


PARTS = {"F": "基礎", "G": "基礎梁", "C": "柱", "B": "梁", "S": "床板", "W": "壁", "O": "開口", "L": "案件全体"}
PART_ORDER = list(PARTS)

# 部材の種類ごとに数える行。size: 寸法の行と、値が要る欄。level: 高さの基準の行（印で決める）。
# 独立基礎は高さ（成）を別の行で見て、天端は取込の既定に無い（読んだ基礎でも不明・一覧の P-F3・P-F4）
_DIMS = ("width", "depth", "height")
TYPE_ROWS: dict[str, dict[str, Any]] = {
    "FND": {"size": (("P-F2", ("width", "depth")), ("P-F3", ("height",))), "level": ("P-F4",), "no_default": True},
    "FGB": {"size": (("P-G2", _DIMS),), "level": ("P-G3",)},
    "COL": {"size": (("P-C2", _DIMS),), "level": ("P-C4",)},
    "GIR": {"size": (("P-B2", _DIMS),), "level": ("P-B3",)},
    "BEM": {"size": (("P-B2", _DIMS),), "level": ("P-B3",)},
    "SLB": {"size": (("P-S2", _DIMS),), "level": ("P-S3",)},
    # 壁: 高さの基準が既定なら、種類（全高とみなす）・下端・上端が既定
    "WAL": {"size": (("P-W2", _DIMS),), "level": ("P-W3", "P-W4", "P-W5")},
}

_SIZE_CODES = {code for spec in TYPE_ROWS.values() for code, _fields in spec["size"]}

# 壁の答えから作れなかった区間の理由の符号 → 足りない数字の行（`wall_answer_sync` の聞く理由）。無い符号は P-W1
WALL_ASK_ROWS: dict[str, str] = {
    "no_thickness": "P-W2", "thickness_ambiguous": "P-W2", "no_band": "P-W2",
    "unknown_kind": "P-W3",
    "no_bottom": "P-W4", "uneven_bottom": "P-W4", "koshi_below_bottom": "P-W4",
    "no_top": "P-W5", "uneven_top": "P-W5", "no_clear_height": "P-W5", "bad_height": "P-W5",
    "unknown_koshi_from": "P-W6",
    "no_opening_height": "P-O2",
    "no_floor_level": "P-L1",
}

# 軸組図の網掛けを読めなかった理由（elevation_walls の status）の言葉
ELEVATION_STATUS_LABELS = {"no_text": "文字の層が無い", "no_legend": "RC壁の凡例が無い", "no_elevation": "軸組図の題と通り芯が無い",
                           "no_scale": "縮尺が決まらない", "time_budget": "読む時間の上限を超えた",
                           "timeout": "線を読み終えられない", "too_large": "線が大きすぎる", "error": "線を読めない"}


def _positive(value: Any) -> bool:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return False
    return number == number and number > 0


def _marks(member: Mapping[str, Any]) -> set[str]:
    extracted = member.get("ai_extracted")
    evidence = extracted.get("input_evidence") if isinstance(extracted, Mapping) else None
    fields = evidence.get("unresolved_fields") if isinstance(evidence, Mapping) else None
    return {f for f in fields or [] if isinstance(f, str)}


def _reviewed_level(member: Mapping[str, Any]) -> bool:
    properties = member.get("properties")
    review = properties.get("input_review") if isinstance(properties, Mapping) else None
    return isinstance(review, Mapping) and review.get("level_value_m") is not None


def _from_reading(member: Mapping[str, Any]) -> bool:
    flag = member.get("from_reading")
    return bool(flag) if flag is not None else member.get("ai_extracted") is not None


def member_states(member: Mapping[str, Any]) -> dict[str, str]:
    """部材 1 本の、一覧の行ごとの得方（数える行の無い種類は空）"""
    spec = TYPE_ROWS.get(str(member.get("type") or ""))
    if spec is None:
        return {}
    reading = _from_reading(member) and not member.get("wall_answer")
    out: dict[str, str] = {}
    for code, fields in spec["size"]:
        if not all(_positive(member.get(f)) for f in fields):
            out[code] = MISSING
        else:
            out[code] = READ if reading else ANSWER
    marks = _marks(member)
    if _reviewed_level(member) or not reading:
        level = ANSWER
    elif "level.special" in marks:
        level = MISSING          # 括弧つきの符号で、天端の数が書かれていない（既定も入れない）
    elif "level.assumed" in marks:
        level = DEFAULT
    elif spec.get("no_default"):
        level = MISSING          # 独立基礎の天端は読む道も既定も無い
    else:
        level = READ
    for code in spec["level"]:
        out[code] = level
    return out


def page_roles_count(drawings: list[dict], records: Mapping[str, Mapping[str, Any]],
                     members: list[dict] | None = None,
                     section_readings: list[dict] | None = None) -> dict[str, Any]:
    """頁を役割ごとに数える（頁の行き先の台帳 `reading/page_ledger.py` の数え）。部材を読む役割（READ_ROLES）と
    軸組図の壁の網掛けを今の読みの版で読めた頁は read、ほかは skipped。文字の無い頁（unreadable）・役割が図名で決まらない頁
    （untitled）・文字を読んでいない図面の頁（unread_drawing_pages）・網掛けを読めなかった理由（elevation_unread）は別に数え、
    行き先ごとの数（destinations）と行き先の決まっていない頁の数（unsettled）を添える（2026-11-28 W5 の (2)）"""
    from src.services.reading.page_ledger import page_ledger, summarize

    return summarize(page_ledger(drawings, records, members, section_readings))


def _floor_sort(floors: list[dict]) -> dict[str, tuple]:
    out = {}
    for f in floors:
        value = f.get("elevation")
        try:
            elevation = float(value) if value is not None else float("inf")
        except (TypeError, ValueError):
            elevation = float("inf")
        out[str(f.get("id"))] = (elevation, str(f.get("name") or ""))
    return out


def pickup(members: list[dict], floors: list[dict], drawings: list[dict],
           records: Mapping[str, Mapping[str, Any]], settings: Mapping[str, Any] | None
           ) -> tuple[dict[str, Any], list[dict]]:
    """案件の拾いこぼしの数え（見張りの結果の `pickup`）と、確かめた項目 1 行"""
    names = {str(f.get("id")): str(f.get("name") or "") for f in floors}
    order = _floor_sort(floors)
    states: Counter = Counter()
    groups: dict[tuple[str, str, str], dict[str, Any]] = {}

    def group(code: str, floor_id: str, state: str) -> dict[str, Any]:
        return groups.setdefault((code, floor_id, state), {
            "code": code, "title": ROWS[code].title, "part": PARTS[code[2]], "floor_id": floor_id,
            "floor": names.get(floor_id) or "（今は無い階）", "state": state, "state_label": STATE_LABELS[state],
            "count": 0, "members_m2": 0.0, "sections": 0, "sized": 0, "high_m2": None})

    counted_members = 0
    confirmed_default = 0   # 答えのうち、取込が既定で埋めた高さの基準を人がそのまま確かめた・直した数（既定の出所を隠さない）
    for member in members:
        found = member_states(member)
        if not found:
            continue
        counted_members += 1
        floor_id = str(member.get("floor_id"))
        # 寸法が不明の部材は数量が決まらない（保存値は前の計算の残りで、帳票も数えない）。面積は足さず、数だけ数える
        sized = all(state != MISSING for code, state in found.items() if code in _SIZE_CODES)
        area = float(member.get("adopted") or 0.0) if sized else 0.0
        assumed_then_reviewed = _reviewed_level(member) and "level.assumed" in _marks(member)
        level_codes = set(TYPE_ROWS[str(member.get("type"))]["level"])
        for code, state in found.items():
            states[state] += 1
            if assumed_then_reviewed and code in level_codes and state == ANSWER:
                confirmed_default += 1
            if state in (DEFAULT, MISSING):
                row = group(code, floor_id, state)
                row["count"] += 1
                row["members_m2"] += area

    asks = saved_wall_asks(settings) or {"groups": []}
    for item in asks["groups"]:
        # 読み直し待ちで据え置いた答えの壁は部材として残っている（不明の区間に数えない・2026-11-21 C1 (2)）
        if not isinstance(item, Mapping) or item.get("code") == WALL_ASK_STALE:
            continue
        row = group(WALL_ASK_ROWS.get(str(item.get("code")), "P-W1"), str(item.get("floor_id")), MISSING)
        row["sections"] += int(item.get("count") or 0)
        sized = int(item.get("sized") or 0)
        if sized:
            row["sized"] += sized
            row["high_m2"] = round((row["high_m2"] or 0.0) + float(item.get("high_m2") or 0.0), 2)

    rows = sorted(groups.values(), key=lambda r: (PART_ORDER.index(r["code"][2]), r["code"],
                                                  order.get(r["floor_id"], (float("inf"), "")), r["state"]))
    for row in rows:
        row["members_m2"] = round(row["members_m2"], 2)
    sections = sum(r["sections"] for r in rows)
    sized_rows = [r for r in rows if r["sized"]]
    totals = {
        "members": counted_members,
        READ: states[READ], ANSWER: states[ANSWER], DEFAULT: states[DEFAULT], MISSING: states[MISSING],
        "answer_confirmed_default": confirmed_default,
        "default_m2": round(sum(r["members_m2"] for r in rows if r["state"] == DEFAULT), 2),
        "missing_m2": round(sum(r["members_m2"] for r in rows if r["state"] == MISSING), 2),
        "missing_sections": sections,
        "missing_sized_sections": sum(r["sized"] for r in rows),
        "missing_high_m2": (round(sum(r["high_m2"] for r in sized_rows), 2) if sized_rows
                            else (None if sections else 0.0)),
    }
    pages = page_roles_count(drawings, records, members, (settings or {}).get("section_readings"))
    result = {"rows": rows, "totals": totals, "pages": pages}
    return result, [_check(totals, pages)]


def _check(totals: Mapping[str, Any], pages: Mapping[str, Any]) -> dict[str, Any]:
    said = []
    if totals[DEFAULT]:
        said.append(f"既定値で埋めた数字 {totals[DEFAULT]} 件（その数字に頼る型枠 約{amount_number(totals['default_m2'])}㎡）")
    if totals[MISSING] or totals["missing_sections"]:
        parts = []
        if totals[MISSING]:
            parts.append(f"部材の数字 {totals[MISSING]} 件（その部材の型枠 約{amount_number(totals['missing_m2'])}㎡）")
        if totals["missing_sections"]:
            high = totals["missing_high_m2"]
            parts.append(f"壁の答えから作れなかった区間 {totals['missing_sections']} 件"
                         + (f"（見込みの上限 約{amount_number(high)}㎡・量の分かる {totals['missing_sized_sections']} 件）"
                            if high else "（量は分からない）"))
        said.append("不明 " + "・".join(parts))
    if totals.get("answer_confirmed_default"):
        said.append(f"人が答えた数字のうち、既定値を確かめた・直した物 {totals['answer_confirmed_default']} 件")
    skipped = pages.get("skipped") or {}
    if skipped:
        said.append("部材を読まずに飛ばした頁 " + "・".join(
            f"{ROLE_LABELS.get(role, role)} {count} 頁" for role, count in sorted(skipped.items(), key=lambda kv: -kv[1])))
    elevation_read = (pages.get("read") or {}).get("SECTION")
    if elevation_read:
        said.append(f"軸組図の壁の網掛けを読んだ頁 {elevation_read} 頁")
    unread = pages.get("elevation_unread") or {}
    if unread:
        said.append("壁の網掛けを読めなかった頁 " + "・".join(
            f"{ELEVATION_STATUS_LABELS.get(status, status)} {count} 頁"
            for status, count in sorted(unread.items(), key=lambda kv: -kv[1])))
    others = [f"{label} {pages[key]} 頁" for key, label in (("untitled", "役割が図名で決まらない"),
                                                           ("unreadable", "文字の無い"),
                                                           ("unread_drawing_pages", "文字を読んでいない図面の"))
              if pages.get(key)]
    if others:
        said.append("・".join(others))
    if pages.get("unsettled"):
        from src.services.reading.page_ledger import DESTINATIONS

        said.append(f"行き先の決まっていない頁 {pages['unsettled']} 頁（" + "・".join(
            f"{DESTINATIONS[d][0]} {n} 頁" for d, n in sorted((pages.get("destinations") or {}).items(), key=lambda kv: -kv[1])
            if not DESTINATIONS[d][1]) + "）")
    suspect = bool(totals[DEFAULT] or totals[MISSING] or totals["missing_sections"])
    return dict(watch=KIND, label=LABEL,
                target=f"部材 {totals['members']} 本・数字 {sum(totals[s] for s in (READ, ANSWER, DEFAULT, MISSING))} 件"
                       f"・頁 {pages.get('pages', 0)} 頁",
                result="suspect" if suspect else "ok",
                detail="、".join(said) or "既定値で埋めた数字・不明の数字は無い")
