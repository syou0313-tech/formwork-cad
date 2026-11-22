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
from typing import Any, Mapping

from .core import amount_number
from .wall_answer_asks import STALE as WALL_ASK_STALE
from .wall_answer_asks import saved_record as saved_wall_asks

KIND = "pickup"
LABEL = "拾いこぼし（拾う物の一覧）"
READ, ANSWER, DEFAULT, MISSING = "read", "answer", "default", "missing"
STATE_LABELS = {READ: "図面から読んだ", ANSWER: "人が答えた・入れた", DEFAULT: "既定値で埋めた", MISSING: "不明"}

# 拾う物の一覧の番号と数字の名前（正本はこの定数。`docs/PICKUP_LIST.md` は人が読む写しで、試験でずれを見る）。
# 番号は使い回さない
ROWS: dict[str, str] = {
    "P-F1": "平面の位置（通り芯からの寄り）",
    "P-F2": "平面の大きさ（幅×奥行）",
    "P-F3": "高さ（成）",
    "P-F4": "天端・下端の高さ（基礎の天端 GL±・1FL−）",
    "P-F5": "斜面（ハンチ）の有無と寸法",
    "P-G1": "平面の位置・長さ（通り芯の上か寄り）",
    "P-G2": "幅 b・せい D",
    "P-G3": "天端の高さ（1FL−400 など）",
    "P-G4": "底盤（耐圧盤）の範囲・厚さ・天端",
    "P-C1": "平面の位置",
    "P-C2": "幅 b×せい D（円柱は径）",
    "P-C3": "下端（最下階は基礎梁の上面、基礎柱は独立基礎の上面）",
    "P-C4": "上端（直上階の床板の上面）",
    "P-B1": "平面の位置・長さ（芯と寄り）",
    "P-B2": "幅 b・せい D",
    "P-B3": "天端の高さ（FL−、括弧の符号、小梁は床板の下端）",
    "P-B4": "片持ちの先の形・長さ",
    "P-S1": "区画の範囲（梁で囲まれた区画・吹抜け）",
    "P-S2": "厚さ t",
    "P-S3": "天端の高さ（段差・下がり）",
    "P-S4": "型枠の区分（デッキ・断熱兼用・打放）",
    "P-W1": "平面の位置・長さ（通り芯の区間・柱の面から柱の面まで）",
    "P-W2": "厚さ t",
    "P-W3": "種類（全高／腰壁／垂壁／腰壁＋垂壁）",
    "P-W4": "下端（下の部材の天端＝床板・梁・基礎梁）",
    "P-W5": "上端（上の部材の下端＝梁・床板）",
    "P-W6": "腰壁の高さ（FL から・下の部材の天端から）",
    "P-W7": "垂壁の高さ（上端から）",
    "P-W8": "地上の壁（意匠の壁・パラペット・立上り）",
    "P-O1": "開口の位置（壁の中の横の位置・下端の高さ）",
    "P-O2": "開口の幅・高さ（建具の内法）",
    "P-O3": "開口の種類（窓・扉・設備の孔）",
    "P-O4": "梁の貫通孔（スリーブ）",
    "P-L1": "階の高さ（各 FL）",
    "P-L2": "階ごとの図面の原点のずれ",
    "P-L3": "縮尺",
    "P-L4": "構造の種類（RC・S・SRC・壁式）",
}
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

# 取込が部材を読む頁の役割（`batch_import_service`）。ほかの役割の頁は、分けた上で何も読まない
READ_ROLES = ("FLOOR_PLAN", "SCHEDULE", "COLUMN_KEY")
ROLE_LABELS = {"FLOOR_PLAN": "伏図", "SCHEDULE": "断面リスト", "COLUMN_KEY": "柱の符号の図",
               "SECTION": "軸組図・断面図・矩計", "DETAIL": "詳細図・配筋図・架構図",
               "COVER_OR_NOTES": "表紙・特記・標準図", "OTHER": "その他（スリーブ・杭など）"}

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


def page_roles_count(drawings: list[dict], records: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """頁を役割ごとに数える。部材を読む役割（READ_ROLES）は read、ほかは skipped。役割は保存した仕分けを先に、
    無ければ図面の文字の記録の図名で決める。文字の無い頁（unreadable）・役割が図名で決まらない頁（untitled）・
    文字を読んでいない図面の頁（unread_drawing_pages）は別に数える。
    軸組図の RC 壁の網掛けを今の読みの版で読めた頁（2026-11-20）は read に、その役割で数える（壁の種類・高さの読み）。
    読めなかった頁は skipped のまま、読めない理由（status）ごとに elevation_unread に数える（古い版の読みは数えない＝読み直し待ち）。
    文字の層の無い軸組図の頁（読みに回らない）は no_text で数える。仕分けに失敗した頁（ok が False・役割 OTHER のまま保存
    される）の役割は数えず、図名で決める（2026-11-20 第 31 回・照合用のほかの案件で見つけた）"""
    from src.services.drawing_text_reading import classify_title
    from src.services.elevation_walls import READER_VERSION, page_read

    read: Counter = Counter()
    skipped: Counter = Counter()
    elevation_unread: Counter = Counter()
    untitled = unreadable = unread_pages = pages_total = 0
    for drawing in drawings:
        page_count = int(drawing.get("page_count") or 0)
        pages_total += page_count
        saved = {int(e["page"]): e.get("role") for e in drawing.get("page_roles") or []
                 if isinstance(e, Mapping) and isinstance(e.get("page"), int) and e.get("role") and e.get("ok") is not False}
        record = records.get(str(drawing.get("id")))
        record_pages = (record or {}).get("pages") or {}
        no_text = {int(p) for p in (record or {}).get("unreadable") or [] if str(p).isdigit()}
        for page in range(1, page_count + 1):
            role = saved.get(page)
            if role is None:
                if record is None:
                    unread_pages += 1
                    continue
                if page in no_text:
                    unreadable += 1
                    continue
                entry = record_pages.get(str(page))
                title = entry.get("title") if isinstance(entry, Mapping) else None
                role = classify_title(title)[0] if title else None
            entry = record_pages.get(str(page))
            elevation = entry.get("elevation_walls") if isinstance(entry, Mapping) else None
            if role is None:
                untitled += 1
            elif role in READ_ROLES or page_read(elevation):
                read[role] += 1
            else:
                skipped[role] += 1
                if isinstance(elevation, Mapping) and elevation.get("version") == READER_VERSION:
                    elevation_unread[str(elevation.get("status") or "error")] += 1
                elif role == "SECTION" and elevation is None and page in no_text:
                    elevation_unread["no_text"] += 1      # 文字の層が無いので網掛けを読みに回していない
    return {"pages": pages_total, "read": dict(read), "skipped": dict(skipped), "untitled": untitled,
            "unreadable": unreadable, "unread_drawing_pages": unread_pages, "elevation_unread": dict(elevation_unread)}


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
            "code": code, "title": ROWS[code], "part": PARTS[code[2]], "floor_id": floor_id,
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
    pages = page_roles_count(drawings, records)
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
    suspect = bool(totals[DEFAULT] or totals[MISSING] or totals["missing_sections"])
    return dict(watch=KIND, label=LABEL,
                target=f"部材 {totals['members']} 本・数字 {sum(totals[s] for s in (READ, ANSWER, DEFAULT, MISSING))} 件"
                       f"・頁 {pages.get('pages', 0)} 頁",
                result="suspect" if suspect else "ok",
                detail="、".join(said) or "既定値で埋めた数字・不明の数字は無い")
