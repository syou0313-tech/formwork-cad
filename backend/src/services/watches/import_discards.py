"""取込で捨てた・飛ばした物の記録と、その疑い（黙って捨てない・計画の追記 9 の 2-1・2026-11-12）。

取込の 1 頁ごとに、床板にしなかった区画（梁で閉じない・階段や吹抜などの文字で飛ばした・符号が食い違った）の数と面積、
部材にならない符号、鉄骨として飛ばした符号、外した柱を、案件の設定の保護するキー import_discards に残す（小さく保つ）。
取込のたびに同じ階・図面・頁・範囲の分だけを置き換える。

見張りはこの記録から:
- 面積の物は床の網羅の材料にする（吹抜などとして飛ばした区画は「覆う側」に数え、根拠の文に件数と面積を書く）
- 部材にならない符号は人に聞く疑い（量は不明。読取確認で対象外にした符号・今は部材にある符号は出さない）
- 鉄骨として飛ばした符号と外した柱は、知らせる疑い（描き方の知識 7 の扱い。答えが無くても片付いた扱い）
- 頁の 2 つ目以降の階（図名「R階伏図・PHR階伏図」の PHRF など）を取り込まなかった時は skipped_floors に残し、
  図面のそろいの見張りが「図面に有る階が案件に無い」として聞く（2026-11-14）
- 図面の文字の記録の伏図の符号（drawing_words の symbols・callouts）のうち、符号の表にあって型枠の部材の種類で、
  その階に部材が 0 本の符号も、部材にならない符号の疑いに入れる（取込の記録の無い古い取込でも聞ける・量は不明）
"""
from __future__ import annotations

import re
import unicodedata

from typing import Any

from src.services.drawing_text_reading import ODD_REASON_TEXT, strip_brackets
from src.services.import_sources import ImportSource, import_source_key

from .core import Option, Suspicion, amount_number, fingerprint_of

SETTING_DISCARDS = "import_discards"
# 記録の上限（頁の数）を超えて外した古い頁の数（階の id → 頁の数）。外した事を見張りが根拠の文に書く（C0 (3)・黙って捨てない）
SETTING_DISCARDS_OMITTED = "import_discards_omitted"
MAX_ENTRIES = 300
MAX_NAMES = 20
# 符号の語の行き先（取込の記録 symbol_fates）: AI が部材でないと答えた（理由つきの記録）・置けなかった（質問）・
# 通り芯と同じ綴りで AI に聞かなかった（理由つきの記録）
# ・人が選んだ拾う工区の外として AI に聞かなかった（板 T-K0 の (4)・ER-SRC-28・理由つきの記録）
FATES = ("not_member", "unplaced", "grid_named", "out_of_zone")
REASON_FATES = ("not_member", "grid_named")     # 部材でない理由の付いた行き先
RECORDED_FATES = (*REASON_FATES, "out_of_zone")  # 本数の突き合わせで「行き先あり」に数える行き先
MAX_FATE_SYMBOLS = 60


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _float(value: Any) -> float:
    try:
        return round(float(value or 0), 1)
    except (TypeError, ValueError):
        return 0.0


def entry_from(floor_id, drawing_id, page, reading: dict | None, warnings: list | None, at: str,
               skipped_floors: list[str] | None = None) -> dict | None:
    """1 頁の取込の記録。捨てた物が無ければ None"""
    r = reading or {}
    details = {w.get("code"): (w.get("detail") or {}) for w in warnings or [] if isinstance(w, dict)}
    steel = details.get("W_STEEL_MEMBERS_SKIPPED") or {}
    ended = details.get("W_COLUMNS_END_BELOW") or {}
    odd = r.get("odd_symbols") if isinstance(r.get("odd_symbols"), dict) else {}
    entry = {
        "floor_id": str(floor_id), "drawing_id": str(drawing_id) if drawing_id else None, "page": _int(page), "at": at,
        "open_regions": _int(r.get("bay_open_regions")), "open_area_m2": _float(r.get("bay_open_area")),
        "void_bays": _int(r.get("bay_voids")) + _int(r.get("bay_voids_by_ai")),
        "void_area_m2": round(_float(r.get("bay_void_area")) + _float(r.get("bay_void_area_by_ai")), 1),
        "void_texts": [str(t) for t in (r.get("bay_void_texts") or [])][:MAX_NAMES],
        "conflict_bays": _int(r.get("bay_symbol_conflicts")), "conflict_area_m2": _float(r.get("bay_conflict_area")),
        "unplaced_symbols": sorted({str(s) for s in r.get("unplaced_symbols") or []})[:MAX_NAMES],
        "steel": _int(steel.get("count")), "steel_symbols": [str(s) for s in steel.get("symbols") or []][:MAX_NAMES],
        "columns_removed": _int(ended.get("removed")),
        "columns_removed_symbols": sorted(str(s) for s in (ended.get("symbols") or {}))[:MAX_NAMES],
        "skipped_floors": [str(f) for f in (skipped_floors or [])][:MAX_NAMES],
        # 符号の表の符号を含むのに、符号の形に合わず部材の候補にしなかった語（「2G1」「G1・G2」。件数は切り詰める前の数）
        "odd_symbols": _int(odd.get("count")),
        "odd_symbol_reasons": {str(k): _int(v) for k, v in (odd.get("by_reason") or {}).items() if _int(v)},
        "odd_symbol_texts": [str(t) for t in odd.get("texts") or []][:MAX_NAMES],
    }
    # 名前の一覧を切り詰める前の符号の数（C0 (3)。名前は MAX_NAMES まで・読取の記録は 50 まで）
    unplaced_count = max(len(entry["unplaced_symbols"]), _int(r.get("unplaced_symbol_count")),
                         len({str(s) for s in r.get("unplaced_symbols") or []}))
    if unplaced_count > len(entry["unplaced_symbols"]):
        entry["unplaced_symbol_count"] = unplaced_count
    # AI の答え・図面の語のうち、使えずに捨てた物（C0 (3)。0 の時は書かない＝前の記録と同じ形）
    no_box = r.get("no_box_words") if isinstance(r.get("no_box_words"), dict) else {}
    extra = {
        # 位置の枠が無く符号の候補にできなかった語
        "no_box_words": _int(no_box.get("count")),
        "no_box_texts": [str(t) for t in no_box.get("texts") or []][:MAX_NAMES],
        # AI が答えた柱のうち、通り芯の名前が頁に無く柱にしなかった本数と名前
        "column_answers_off_grid": _int(r.get("column_answers_off_grid")),
        "column_answers_off_grid_at": [str(t) for t in r.get("column_answers_off_grid_at") or []][:MAX_NAMES],
        # AI が挙げた符号の無い壁のうち、上限を超えて読まなかった枚数（と挙げた枚数）
        "walls_answer_cut": _int(r.get("walls_answer_cut")),
        "walls_answered": _int(r.get("walls_answered")) if _int(r.get("walls_answer_cut")) else 0,
        # 使わなかった AI の答え（聞いていない番号・同じ番号の 2 つ目）。聞いた符号の行き先は unplaced で数える
        "answers_outside_request": _int(r.get("answers_outside_request")),
    }
    entry.update({key: value for key, value in extra.items() if value})
    zone = r.get("work_zone_read") if isinstance(r.get("work_zone_read"), dict) else None
    if zone and (_int(zone.get("labels_skipped")) or _int(zone.get("columns_skipped"))):
        # 人が選んだ拾う工区の外として AI に聞かなかった符号の語と柱の交点（板 T-K0 の (4)・黙って捨てない）
        entry["work_zone_skipped"] = {
            "zone": str(zone.get("zone") or ""), "boundary": str(zone.get("boundary") or ""),
            "edge": str(zone.get("edge") or ""), "labels": _int(zone.get("labels_skipped")),
            "columns": _int(zone.get("columns_skipped")),
            "symbols": [str(t) for t in zone.get("symbols_skipped") or []][:MAX_NAMES]}
    fates = r.get("symbol_fates")
    if isinstance(fates, dict):
        # 符号ごとの行き先の本数（2026-11-20 C0 (2)）。この印のある頁は、捨てた物が無くても記録に残す（見張りが
        # 「新しい取込で読んだ頁」と分かり、頁の符号の語の本数と突き合わせる）。符号の数は MAX_FATE_SYMBOLS まで、
        # 超えた分の符号の数を fate_symbols_omitted に残す（その階は本数で比べない）
        kept: dict[str, dict[str, int]] = {}
        omitted = 0
        for fate in FATES:
            if fate == "out_of_zone" and not fates.get(fate):
                continue        # 拾う工区で読む範囲を絞らなかった頁は今までと同じ形
            counts = {str(k): _int(v) for k, v in (fates.get(fate) or {}).items() if _int(v) > 0}
            omitted += max(0, len(counts) - MAX_FATE_SYMBOLS)
            kept[fate] = dict(sorted(counts.items())[:MAX_FATE_SYMBOLS])
        entry["symbol_fates"] = kept
        if omitted:
            entry["fate_symbols_omitted"] = omitted
        return entry
    has_content = any(entry.get(key) for key in ("open_regions", "void_bays", "conflict_bays", "unplaced_symbols",
                                                 "steel", "columns_removed", "skipped_floors", "odd_symbols",
                                                 "no_box_words", "column_answers_off_grid", "walls_answer_cut",
                                                 "answers_outside_request", "work_zone_skipped"))
    return entry if has_content else None


def saved_entries(settings: dict | None) -> list[dict]:
    raw = (settings or {}).get(SETTING_DISCARDS)
    return [e for e in raw if isinstance(e, dict) and isinstance(e.get("floor_id"), str)] if isinstance(raw, list) else []


def omitted_entries(settings: dict | None) -> dict[str, int]:
    """記録の上限を超えて外した古い頁の数（階の id → 頁の数）"""
    raw = (settings or {}).get(SETTING_DISCARDS_OMITTED)
    return {str(k): _int(v) for k, v in raw.items() if _int(v) > 0} if isinstance(raw, dict) else {}


async def record_page(db, project_id, floor_id, drawing_id, page, mode: str, reading: dict | None,
                      warnings: list | None, *, source: ImportSource | None = None) -> dict | None:
    """取込の 1 頁の記録を案件の設定に残す（行の鍵を取って読み直す。その頁の分を置き換える）"""
    from datetime import datetime, timezone

    from sqlalchemy import select
    from sqlalchemy.orm.attributes import flag_modified

    from src.db.models import Project

    project = (await db.execute(select(Project).where(Project.id == project_id).with_for_update()
                                .execution_options(populate_existing=True))).scalar_one()
    before = dict(project.settings or {})
    floor, drawing, number = str(floor_id), (str(drawing_id) if drawing_id else None), _int(page)
    entries = saved_entries(before)
    omitted = omitted_entries(before)
    if source:
        entries = [e for e in entries if not (
            e.get("floor_id") == floor and (
                e.get("source_key") == source.key
                or (not source.rectangles and not e.get("source_key") and drawing and e.get("drawing_id") == drawing
                    and e.get("page") == number)
            )
        )]
    elif mode == "replace":
        entries = [e for e in entries if e.get("floor_id") != floor]
        omitted.pop(floor, None)       # 階を入れ替える取込は、外した古い頁もその階の分は無くなる
    else:
        entries = [e for e in entries
                   if not (e.get("floor_id") == floor and e.get("drawing_id") == drawing and e.get("page") == number)]
    skipped = await skipped_floors_of_page(db, before, floor_id, drawing_id, number)
    entry = entry_from(floor_id, drawing_id, page, reading, warnings, datetime.now(timezone.utc).isoformat(), skipped)
    if entry:
        if source:
            entry["source_key"] = source.key
        entries.append(entry)
    settings = dict(before)
    if len(entries) > MAX_ENTRIES:
        # 上限を超えた古い頁の記録を外す。外した頁の数を階ごとに残す（黙って捨てない・C0 (3)）
        for old in entries[:-MAX_ENTRIES]:
            omitted[old["floor_id"]] = omitted.get(old["floor_id"], 0) + 1
        entries = entries[-MAX_ENTRIES:]
    if omitted:
        settings[SETTING_DISCARDS_OMITTED] = dict(sorted(omitted.items()))
    else:
        settings.pop(SETTING_DISCARDS_OMITTED, None)
    if entries:
        settings[SETTING_DISCARDS] = entries
    else:
        settings.pop(SETTING_DISCARDS, None)
    if settings != before:
        project.settings = settings
        flag_modified(project, "settings")
    await db.commit()
    return entry


async def skipped_floors_of_page(db, settings: dict, floor_id, drawing_id, page: int) -> list[str]:
    """この頁の図名・頁の中の伏図の題・頁の種類の判定が持つ階のうち、取り込まなかった 2 つ目以降の階（取込は 1 頁を 1 つの階に入れる）。

    手がかりの階が 1 つの頁は残さない（その頁を案件のどの階へ入れるかは利用者が決める・図面に有る階の見張りは図名から別に聞く）。
    2 つ以上の時は、取り込んだ階（手がかりに無ければ図名の最初の階＝取込と同じ）以外を残す"""
    from src.db.models import Drawing, Floor
    from src.services.drawing_text_reading import title_floors

    from .drawing_set import floor_key

    floor = await db.get(Floor, floor_id)
    imported = floor_key(getattr(floor, "name", "")) if floor is not None else None
    floors: list[str] = []
    entry = ((((settings or {}).get("drawing_words") or {}).get(str(drawing_id)) or {}).get("pages") or {}).get(str(page)) or {}
    title = unicodedata.normalize("NFKC", str(entry.get("title") or "")).replace(" ", "")
    if _SHARED_FLOORS_TITLE.search(title):
        # 幾つかの階に共通の伏図（「2~4階伏図」）は、同じ頁をそれぞれの階へ取り込む書き方なので、ほかの階を「取り込まなかった
        # 階」にしない（2026-11-14 レビュー。3F へ取り込むたびに 2F・4F を取り込まなかったと根拠の文に残していた）。
        # 案件に無い階は、図面のそろいの見張りが図名の全部の階（title_floors）から聞く
        return []
    if "伏図" in title:
        floors += title_floors(title)
    for sub in entry.get("sub_plans") or []:
        floors += [str(f) for f in sub.get("floors") or []]
    if drawing_id:
        drawing = await db.get(Drawing, drawing_id)
        for role in getattr(drawing, "page_roles", None) or []:
            if isinstance(role, dict) and _int(role.get("page")) == page:
                floors += [str(f) for f in role.get("floor_labels") or []]
    names: dict[str, str] = {}   # 階の鍵 → 最初に見た書き方（手がかりの順＝図名・頁の中の図の題・頁の種類の判定）
    for name in floors:
        key = floor_key(name)
        if key and key not in names:
            names[key] = name
    if len(names) < 2:
        return []
    main = imported if imported in names else next(iter(names))
    return [name for key, name in names.items() if key != main]


# 型枠の部材の種類（符号の表の鉄骨 STL などは数えない）。SLA は床板の旧表記（2026-11-14 レビューで足した）
FORMWORK_TYPES = frozenset({"COL", "GIR", "BEM", "SLB", "SLA", "WAL", "FGB", "FND"})
# 幾つかの階に共通の伏図の図名（「2~4階伏図」「2-4階伏図」「2・3階伏図」: 階の字が最後の数にだけ付く）。
# drawing_text_reading.title_floors が階ごとに開く書き方と同じ（図名は NFKC で「～」「－」を半角にしてから当てる）
_SHARED_FLOORS_TITLE = re.compile(r"(?<![0-9A-Za-z])\d{1,2}[~〜\-・,、]\d{1,2}階")
VERTICAL_TYPES = frozenset({"COL", "WAL"})   # 伏図の柱・壁を下の階へ移す設定があるので、1 つ下の階の部材でも足りる
NOT_MEMBER_PLANS = re.compile(r"スリーブ|地盤改良")
SLAB_TYPES = frozenset({"SLB", "SLA"})   # 一番下の階の頁の床板は、1 つ上の階の部材でも足りる（上の discard_findings）


def page_symbol_candidates(drawings: list[dict], records: dict[str, dict], floors: list[dict],
                           schedule_types: dict[str, str]) -> dict[str, dict[str, dict]]:
    """伏図の頁に書かれた符号のうち、符号の表にあって型枠の部材の種類の物 → {階の id: {符号: {count, pages, callout, type}}}。
    頁の階は図名の最初の階（取込と同じ）。図面の文字の記録の印 plan_extras の無い頁（前の版の記録）は使わない"""
    from src.services.drawing_text_reading import title_floors

    from .drawing_set import floor_key

    by_key = {floor_key(f.get("name")): str(f["id"]) for f in floors}
    out: dict[str, dict[str, dict]] = {}
    for drawing in drawings:
        name = str(drawing.get("filename") or "")
        record = records.get(str(drawing["id"])) or {}
        for page, entry in sorted((record.get("pages") or {}).items(), key=lambda kv: int(kv[0])):
            title = unicodedata.normalize("NFKC", str(entry.get("title") or "")).replace(" ", "")
            # 梁のスリーブ伏図・地盤改良伏図は部材を読む伏図でない（頁の仕分け classify_title と同じ）。岐阜の 67 頁の
            # 「2階梁スリーブ伏図」が 2 階の梁の符号をほぼ同じ数だけ持ち、2 階の語を倍に数えていた（2026-11-20 C0 (2) の測り）。
            # 仕分けの全部（杭・設備・リストを含む図名）にはそろえない（「基礎・杭伏図」の符号の 0 本の質問を消さない・レビュー）
            if "伏図" not in title or NOT_MEMBER_PLANS.search(title) or not entry.get("plan_extras"):
                continue
            in_title = title_floors(title)
            floor_id = by_key.get(floor_key(in_title[0])) if in_title else None
            if floor_id is None:
                continue
            # 1 枚の頁に 2 つ目の伏図（図名の 2 つ目の階・頁の中の小さな図の題）がある時、符号はどちらの図の物か、位置が無いと
            # 決まらない。頁のほかの階に部材があれば在ると数え、無ければ文に「この頁には ◯ の伏図もある」と添える（2026-11-14
            # レビュー・岐阜の「R階伏図・PHR階伏図」の塔屋の符号を RF の符号として聞かない）
            others = list(dict.fromkeys([*in_title[1:], *(f for sub in entry.get("sub_plans") or []
                                                           for f in (sub.get("floors") or []))]))
            other_ids = [by_key[floor_key(f)] for f in others if floor_key(f) in by_key and by_key[floor_key(f)] != floor_id]
            found = [(symbol, _int(count), None) for symbol, count in (entry.get("symbols") or {}).items()]
            found += [(c.get("symbol"), 0, c.get("text")) for c in entry.get("callouts") or [] if isinstance(c, dict)]
            for symbol, count, callout in found:
                kind = schedule_types.get(schedule_symbol(str(symbol or "")))
                if kind not in FORMWORK_TYPES:
                    continue
                item = out.setdefault(floor_id, {}).setdefault(str(symbol), {"count": 0, "pages": [], "callout": None,
                                                                             "type": kind})
                item["count"] += count
                page_key = [str(drawing["id"]), _int(page)]
                if page_key not in item.setdefault("page_keys", []):
                    item["page_keys"].append(page_key)
                if others:
                    item.setdefault("page_floors", [])
                    item["page_floors"] = list(dict.fromkeys([*item["page_floors"], *others]))
                    item["also_floor_ids"] = list(dict.fromkeys([*(item.get("also_floor_ids") or []), *other_ids]))
                if callout:
                    item["callout"] = callout
                where = f"{name} の {page} 頁" if name else f"{page} 頁"
                if where not in item["pages"]:
                    item["pages"].append(where)
    return out


# 符号の前後の括弧（取込は括弧つきの符号を「【FG1】」「≪FG1B≫」の文字のまま残す）。部材・対象外の印は括弧の無い符号なので、
# 外してから比べる（2026-11-13・括弧つきの梁。外さないと、部材がある符号・対象外にした符号がまた疑いに出る）
# 括弧の種類は取込と同じ部品（drawing_text_reading.strip_brackets）で決める（2026-11-20）


def _key(symbol: str) -> str:
    from src.services.unplaced_labels import symbol_key
    return symbol_key(strip_brackets(symbol))


def schedule_symbol(symbol: str) -> str:
    """符号の表を引く鍵。符号の表は大文字にそろえて保存する（member_schedule_service.normalize_symbol）ので、
    図面の「cb50A」でも表の「CB50A」を引く。部材があるかの比べ（_key）は大文字と小文字を区別したまま"""
    from src.services.member_schedule_service import normalize_symbol
    return normalize_symbol(strip_brackets(symbol))


def _area_text(area_m2: float) -> str:
    """件数のある区画の面積の書き方。量の書き方の部品で書き、0.05㎡ 未満を「約 0㎡」にしない（1 件以上あるのに
    無いように読める・2026-11-15 レビュー）"""
    if abs(float(area_m2 or 0)) < 0.05:
        return "0.05㎡ 未満"
    return f"約 {amount_number(area_m2)}㎡"


def symbol_shortfalls(entries: list[dict], floors: list[dict], members: list[dict], dismissed_keys: dict[str, set[str]],
                      page_symbols: dict[str, dict[str, dict]] | None, lowest: str | None,
                      above_lowest: str | None, verticals_below: bool = False) -> dict[str, dict[str, dict]]:
    """頁の符号の語の本数と、部材＋理由つきの記録の本数の突き合わせ（2026-11-20 C0 (2)・1 本でも部材があれば済みとしない）。

    比べるのは、その符号の語が載る頁が全部、行き先の本数を残す取込（symbol_fates）で読まれた階だけ（古い取込の階は
    凡例・表の語を見分けられないので比べない。部材が 0 本の符号は今までどおり discard_findings が聞く）。
    行き先あり = その階の同じ符号の部材の本数 + AI が部材でないと答えた本数（凡例・表・別の図の文字）+ 通り芯と同じ綴りの本数。
    読取確認で対象外にした符号・部材が 0 本の符号・注記だけの符号（本数が分からない）・床板（区画をまとめた 1 枚がある）・
    頁にほかの階の伏図もある符号（図名「2~4階伏図」・頁の中の小さな図。どの階の部材か決まらない）・「下の階」の設定の案件の
    柱と壁（verticals_below。その階の柱・壁は 1 つ上の階の頁から来る）は比べない。同じ階の伏図が 2 件あり片方だけ取り込んだ
    階も比べない（頁が全部、行き先の本数を持つ時だけ）。
    → {階の id: {符号: {words, members, recorded, unplaced, missing}}}"""
    names = {str(f["id"]) for f in floors}
    counted: dict[str, dict[str, int]] = {}
    by_schedule: dict[str, dict[str, int]] = {}
    for member in members:
        if member.get("name"):
            floor = str(member.get("floor_id"))
            key = _key(str(member["name"]))
            counted.setdefault(floor, {})[key] = counted.get(floor, {}).get(key, 0) + 1
            row = schedule_symbol(str(member["name"]))
            by_schedule.setdefault(floor, {})[row] = by_schedule.get(floor, {}).get(row, 0) + 1
    fated: dict[str, dict[tuple[str, int], dict]] = {}
    for entry in entries:
        if isinstance(entry.get("symbol_fates"), dict) and not entry.get("fate_symbols_omitted"):
            fated.setdefault(str(entry.get("floor_id")), {})[(str(entry.get("drawing_id")), _int(entry.get("page")))] = entry
    out: dict[str, dict[str, dict]] = {}
    for floor_id, symbols in (page_symbols or {}).items():
        pages = fated.get(floor_id) or {}
        if floor_id not in names or not pages:
            continue
        for symbol, item in symbols.items():
            words = _int(item.get("count"))
            keys = [tuple(k) for k in item.get("page_keys") or []]
            key = _key(symbol)
            if words <= 0 or not keys or any((str(d), _int(p)) not in pages for d, p in keys) \
                    or key in dismissed_keys.get(floor_id, set()) or item.get("type") in SLAB_TYPES \
                    or item.get("also_floor_ids") or item.get("page_floors") \
                    or (verticals_below and item.get("type") in VERTICAL_TYPES):
                continue   # 床板は網掛けの区画ごとに符号を書き、製品は区画をまとめた 1 枚にもなるので本数で比べない（面積は床の網羅が見る）
            own = counted.get(floor_id, {}).get(key, 0)
            same_row = {_key(other) for other in symbols if schedule_symbol(other) == schedule_symbol(symbol)}
            if len(same_row) == 1:
                own = max(own, by_schedule.get(floor_id, {}).get(schedule_symbol(symbol), 0))
            if own == 0:
                continue   # 部材が 0 本の符号は discard_findings が聞く（下の階・上の階の部材で足りる扱いもそちら）
            have = own
            if item.get("type") in SLAB_TYPES and floor_id == lowest and above_lowest:
                have = max(have, counted.get(above_lowest, {}).get(key, 0))
            recorded = unplaced = 0
            for (drawing_id, page), entry in pages.items():
                if (drawing_id, page) not in keys:
                    continue
                fates = entry["symbol_fates"]
                recorded += sum(_int(n) for fate in RECORDED_FATES for s, n in (fates.get(fate) or {}).items()
                                if _key(s) == key)
                unplaced += sum(_int(n) for s, n in (fates.get("unplaced") or {}).items() if _key(s) == key)
            missing = words - have - recorded
            if missing > 0:
                out.setdefault(floor_id, {})[symbol] = {"words": words, "members": have, "recorded": recorded,
                                                        "unplaced": min(unplaced, missing), "missing": missing}
    return out


def _dismissed_symbols(entries: list[dict], page_symbols: dict | None, dismissed: list[dict]) -> dict[str, set[str]]:
    """位置ごとの判断を、別図や別範囲を含む階全体の判断へ広げない。

    この見張りが持つのは頁別の本数と取込時の符号名だけ。位置限定の印と現在の不足位置を照合できない。
    位置の限定がなかった旧形式で、対象の頁がすべて含まれるときだけ、階別の対象外として扱う。
    """
    result: dict[str, set[str]] = {}
    marked: dict[tuple, set] = {}
    for item in dismissed:
        if "positions" in item or item.get("scope") == "label" or item.get("source_id"):
            continue  # 同じ頁の同じ符号でも、判断した時点と今とで未登録の位置が違うことがある
        floor, key = str(item.get("floor_id")), _key(str(item.get("symbol") or ""))
        if "drawing_id" not in item and "page" not in item:
            result.setdefault(floor, set()).add(key)  # 頁を持たない旧形式
        elif item.get("drawing_id") and item.get("scope") == "symbol" and not item.get("partial"):
            marked.setdefault((floor, key), set()).add((str(item["drawing_id"]), _int(item.get("page"))))
    if not marked:
        return result
    pages: dict[tuple, set] = {}
    for floor, symbols in (page_symbols or {}).items():
        for symbol, details in symbols.items():
            pages.setdefault((floor, _key(symbol)), set()).update(
                (str(d), _int(p)) for d, p in details.get("page_keys") or [])
    for entry in entries:
        floor = str(entry.get("floor_id"))
        doc, page = entry.get("drawing_id"), _int(entry.get("page"))
        key = entry.get("source_key")
        partial = key and key != import_source_key(doc, page, "")
        for symbol in entry.get("unplaced_symbols") or []:
            pages.setdefault((floor, _key(symbol)), set()).add(None if partial else (str(doc), page))
    for target, sources in marked.items():
        if pages.get(target) and pages[target] <= sources:
            result.setdefault(target[0], set()).add(target[1])
    return result


def discard_findings(entries: list[dict], floors: list[dict], members: list[dict],
                     dismissed: list[dict], page_symbols: dict[str, dict[str, dict]] | None = None,
                     verticals_below: bool = False, omitted: dict[str, int] | None = None,
                     ) -> tuple[list[Suspicion], list[dict], dict[str, float], dict[str, str]]:
    """記録から、疑い・確かめた項目・階ごとの「覆う側に数える面積」（吹抜など）・階ごとの根拠の文を作る。

    page_symbols: 図面の文字の記録の伏図の符号（page_symbol_candidates）。その階に部材が 0 本の符号を、取込の記録の
    部材にならない符号と合わせて 1 つの疑いにする（取込の記録の無い階でも聞く）
    omitted: 記録の上限を超えて外した古い頁の数（階の id → 頁の数）。確かめた項目の文に書く"""
    names = {str(f["id"]): str(f.get("name")) for f in floors}
    present: dict[str, set[str]] = {}
    for member in members:
        if member.get("name"):
            present.setdefault(str(member.get("floor_id")), set()).add(_key(str(member["name"])))
    # 伏図の柱・壁を 1 つ下の階へ移す設定があるので、柱・壁の符号は 1 つ上の階の頁の符号としても在ると数える
    ordered = sorted(floors, key=lambda f: float(f.get("elevation") or 0.0))
    below = {str(upper["id"]): str(lower["id"]) for lower, upper in zip(ordered, ordered[1:])}
    # 一番下の階（基礎）の伏図に書かれた床板の符号は、1 つ上の階（1 階）の床板の符号としても在ると数える。基礎伏図は 1 階の
    # 床（土間・ピットの上の床）を断面図や引出しで示し、製品は 1 階の床板を 1F に置く（岐阜の 37 頁の A-A 断面図の S30・
    # 2026-11-14）。ほかの階は同じ符号が上の階に有っても数えない（各階の床板の抜けを隠さない）
    lowest = str(ordered[0]["id"]) if ordered else None
    above_lowest = str(ordered[1]["id"]) if len(ordered) > 1 else None
    # 符号の表の引き当ては大文字と小文字を区別しない（CB50A と cb50A は表の同じ行）。頁にもう一方の書き方が無い時は、
    # 表の書き方で作った部材（CB50A）も在ると数える（2026-11-14 レビュー）。両方の書き方がある頁（大梁 B1 と小梁 b1）は区別する
    present_by_schedule: dict[str, set[str]] = {}
    for member in members:
        if member.get("name"):
            present_by_schedule.setdefault(str(member.get("floor_id")), set()).add(schedule_symbol(str(member["name"])))
    vertical_present: dict[str, set[str]] = {}
    for member in members:
        if member.get("name") and str(member.get("type") or "") in VERTICAL_TYPES:
            vertical_present.setdefault(str(member.get("floor_id")), set()).add(_key(str(member["name"])))
    dismissed_keys = _dismissed_symbols(entries, page_symbols, dismissed)
    by_floor: dict[str, list[dict]] = {}
    for entry in entries:
        if entry.get("floor_id") in names:   # 消した階の記録は使わない
            by_floor.setdefault(entry["floor_id"], []).append(entry)
    shortfalls = symbol_shortfalls(entries, floors, members, dismissed_keys, page_symbols, lowest, above_lowest,
                                   verticals_below)
    # 人が選んだ拾う工区の外として AI に聞かなかった符号（階ごと）。部材が 0 本でも読み落としとして聞かない（知らせは別）
    zone_skipped: dict[str, set[str]] = {}
    for entry in entries:
        fates = entry.get("symbol_fates") if isinstance(entry.get("symbol_fates"), dict) else {}
        zone_skipped.setdefault(str(entry.get("floor_id")), set()).update(
            _key(str(s)) for s, n in (fates.get("out_of_zone") or {}).items() if _int(n) > 0)
    # 図面の文字の符号で、その階に部材が 0 本の物（取込の記録の無い階も）
    words_missing: dict[str, dict[str, dict]] = {}
    for floor_id, symbols in (page_symbols or {}).items():
        if floor_id not in names:
            continue
        for symbol, item in symbols.items():
            key = _key(symbol)
            if key in present.get(floor_id, set()) or key in dismissed_keys.get(floor_id, set()):
                continue
            if key in zone_skipped.get(floor_id, set()):
                continue   # 拾う工区の外として聞かなかった（取込の記録の work_zone_skipped で知らせる）
            if item.get("type") in VERTICAL_TYPES and key in vertical_present.get(below.get(floor_id, ""), set()):
                continue
            if any(key in present.get(other, set()) for other in item.get("also_floor_ids") or []):
                continue   # 同じ頁のほかの伏図の階に部材がある
            same_row = {_key(other) for other in symbols if schedule_symbol(other) == schedule_symbol(symbol)}
            if len(same_row) == 1 and schedule_symbol(symbol) in present_by_schedule.get(floor_id, set()):
                continue   # 頁にもう一方の書き方が無く、表の書き方の部材がある
            if (item.get("type") in SLAB_TYPES and floor_id == lowest and above_lowest
                    and key in present.get(above_lowest, set())):
                continue
            words_missing.setdefault(floor_id, {})[symbol] = item
        if words_missing.get(floor_id) or shortfalls.get(floor_id):
            by_floor.setdefault(floor_id, [])
    omitted = {k: v for k, v in (omitted or {}).items() if k in names and v > 0}
    for floor_id in omitted:
        by_floor.setdefault(floor_id, [])

    suspicions, checks, explained, notes = [], [], {}, {}
    for floor_id, items in sorted(by_floor.items(), key=lambda kv: names[kv[0]]):
        name = names[floor_id]
        total = {key: sum(_float(e.get(key)) if key.endswith("_m2") else _int(e.get(key)) for e in items)
                 for key in ("open_regions", "open_area_m2", "void_bays", "void_area_m2", "conflict_bays",
                             "conflict_area_m2", "steel", "columns_removed")}
        texts = sorted({t for e in items for t in e.get("void_texts") or []})[:MAX_NAMES]
        if items:
            explained[floor_id] = total["void_area_m2"]
        parts = []
        if total["open_regions"]:
            parts.append(f"梁で閉じない区画 {total['open_regions']} 件 {_area_text(total['open_area_m2'])}（建物の外を含む）")
        if total["void_bays"]:
            parts.append(f"文字や AI の判断で床にしなかった区画 {total['void_bays']} 件 {_area_text(total['void_area_m2'])}"
                         + (f"（{'・'.join(texts[:5])}）" if texts else "") + "は覆う側に数えた")
        if total["conflict_bays"]:
            parts.append(f"符号が食い違って区画から作らなかった所 {total['conflict_bays']} 件 {_area_text(total['conflict_area_m2'])}")
        skipped = sorted({f for e in items for f in e.get("skipped_floors") or []})
        if skipped:
            parts.append(f"図名・頁の中の図の題の 2 つ目以降の階 {'・'.join(skipped)} を取り込まなかった（図面のそろいで聞く）")
        if parts:
            notes[floor_id] = "取込の記録: " + "・".join(parts)

        unplaced = sorted({s for e in items for s in e.get("unplaced_symbols") or []
                           if _key(s) not in dismissed_keys.get(floor_id, set())
                           and _key(s) not in present.get(floor_id, set())})
        from_words = {s: i for s, i in (words_missing.get(floor_id) or {}).items()
                      if _key(s) not in {_key(u) for u in unplaced}}
        odd_count = sum(_int(e.get("odd_symbols")) for e in items)
        odd_texts = sorted({t for e in items for t in e.get("odd_symbol_texts") or []})
        no_box_count = sum(_int(e.get("no_box_words")) for e in items)
        no_box_texts = sorted({t for e in items for t in e.get("no_box_texts") or []})
        # 記録の名前の上限（MAX_NAMES）で名前を省いた、置けなかった符号の数（頁ごとの切る前の数との差の和）
        unplaced_unnamed = sum(max(0, _int(e.get("unplaced_symbol_count")) - len(e.get("unplaced_symbols") or []))
                               for e in items)
        short = shortfalls.get(floor_id) or {}
        if unplaced or from_words or odd_count or short or no_box_count or unplaced_unnamed:
            named = [*unplaced, *from_words, *odd_texts, *no_box_texts,
                     *(s for s in short if _key(s) not in {_key(u) for u in unplaced})]
            listed = "・".join(named[:10]) + (" ほか" if len(named) > 10 else "")
            said = []
            if unplaced:
                said.append(f"取込で、図面に書かれた符号 {len(unplaced)} 件が部材になりませんでした"
                            f"（{'・'.join(unplaced[:10])}{' ほか' if len(unplaced) > 10 else ''}）")
            if unplaced_unnamed:
                # 名前の上限で省いた分は、今は部材にある・対象外にした符号かどうかを決められないので、最大の数で聞く
                said.append(f"取込で部材にならなかった符号のうち、記録の上限で名前を省いた物が最大 {unplaced_unnamed} 件あります"
                            "（取込の警告と読取確認で確かめてください）")
            if from_words:
                words_text = "・".join(
                    (f"{s}（注記「{i['callout']}」・本数は分からない）" if i.get("callout") else f"{s} ×{i['count']}")
                    for s, i in sorted(from_words.items())[:10])
                pages = sorted({p for i in from_words.values() for p in i.get("pages") or []})
                said.append(f"伏図（{'・'.join(pages[:3])}）に書かれ、符号の表にあるのに、この階に部材が 0 本の符号: "
                            f"{words_text}{' ほか' if len(from_words) > 10 else ''}")
                shared = sorted({f for i in from_words.values() for f in i.get("page_floors") or []})
                if shared:
                    said.append(f"この頁には {'・'.join(shared)} の伏図もあり、符号の一部はその階の物かもしれません")
            if short:
                short_text = "・".join(
                    f"{s}（図面 {i['words']} 本・部材 {i['members']} 本"
                    + (f"・部材でない答え {i['recorded']} 本" if i["recorded"] else "")
                    + f"・行き先の無い {i['missing']} 本" + (f"、うち取込で置けなかった {i['unplaced']} 本" if i["unplaced"] else "")
                    + "）" for s, i in sorted(short.items())[:10])
                said.append(f"伏図に書かれた本数より部材が少ない符号: {short_text}{' ほか' if len(short) > 10 else ''}")
            if odd_count:
                reasons: dict[str, int] = {}
                for e in items:
                    for reason, n in (e.get("odd_symbol_reasons") or {}).items():
                        reasons[reason] = reasons.get(reason, 0) + _int(n)
                reason_text = "・".join(f"{ODD_REASON_TEXT.get(k, k)} {n} 件" for k, n in sorted(reasons.items()))
                said.append(f"符号の表の符号を含むのに、書き方が符号の形に合わず読まなかった語 {odd_count} 件"
                            f"（{'・'.join(odd_texts[:10])}{' ほか' if len(odd_texts) > 10 else ''}。{reason_text}）")
            if no_box_count:
                said.append(f"図面の文字の層に位置の枠が無く、符号の候補にできなかった語 {no_box_count} 件"
                            f"（{'・'.join(no_box_texts[:10])}{' ほか' if len(no_box_texts) > 10 else ''}）")
            suspicions.append(Suspicion(
                key=f"discard_symbols:{floor_id}", kind="discard_symbols", title=f"{name}の部材にならない符号",
                location={"floors": [name], "floor_id": floor_id},
                evidence="。".join(said),
                low_m2=None, high_m2=None, handling="ask",
                question="読取確認で、部材を足すか、理由を付けて対象外にしてください。どう扱いますか",
                options=(Option("checked", "読取確認で確かめた（足した・対象外にした）", resolves=True),
                         Option("separate", "別途（この見積に含めない）", resolves=True,
                                condition=f"{name}の符号 {listed} の部材は別途"),
                         Option("later", "あとで確かめる", resolves=False)),
                recommended=None, convention=10,
                # 図面の文字の符号が無い時は前と同じ指紋（答えた疑いを出し直さない）
                fingerprint=fingerprint_of(["discard_symbols", floor_id, unplaced]
                                           + ([sorted(from_words)] if from_words else [])
                                           + ([odd_texts] if odd_texts else [])
                                           + ([["no_box", *no_box_texts]] if no_box_count else [])
                                           + ([["unnamed", unplaced_unnamed]] if unplaced_unnamed else [])
                                           # 本数の不足が無い時は前と同じ指紋。本数は入れない（部材を 1 本足し引きしても、答えた疑いを
                                           # 出し直さない・レビュー）
                                           + ([["short", *sorted(short)]] if short else []))))
        if total["steel"]:
            symbols = sorted({s for e in items for s in e.get("steel_symbols") or []})
            suspicions.append(Suspicion(
                key=f"discard_steel:{floor_id}", kind="discard_steel", title=f"{name}の鉄骨として外した符号",
                location={"floors": [name], "floor_id": floor_id},
                evidence=f"符号表で鉄骨の部材になっている符号 {total['steel']} 件を、型枠の対象外として外しました"
                         f"（{'・'.join(symbols[:10])}）",
                low_m2=None, high_m2=None, handling="notify", question="鉄骨で正しいですか",
                options=(Option("steel", "鉄骨で正しい（型枠は要らない）", resolves=True),
                         Option("rc", "RC の部材だった（符号表を直して取り込み直す）", resolves=False)),
                recommended="steel", convention=7,
                fingerprint=fingerprint_of(["discard_steel", floor_id, symbols, total["steel"]])))
        if total["columns_removed"]:
            symbols = sorted({s for e in items for s in e.get("columns_removed_symbols") or []})
            suspicions.append(Suspicion(
                key=f"discard_columns:{floor_id}", kind="discard_columns", title=f"{name}で外した柱",
                location={"floors": [name], "floor_id": floor_id},
                evidence=f"柱リストでこの階に無い符号の柱 {total['columns_removed']} 本を、下の階で終わる柱として外しました"
                         f"（{'・'.join(symbols[:10])}）",
                low_m2=None, high_m2=None, handling="notify", question="外して正しいですか",
                options=(Option("ok", "外して正しい", resolves=True),
                         Option("restore", "この階にも柱がある（部材の一覧で復元する）", resolves=False)),
                recommended="ok", convention=6,
                fingerprint=fingerprint_of(["discard_columns", floor_id, symbols, total["columns_removed"]])))
        zone_items = [e["work_zone_skipped"] for e in items if isinstance(e.get("work_zone_skipped"), dict)]
        if zone_items:
            labels = sum(_int(z.get("labels")) for z in zone_items)
            cols = sum(_int(z.get("columns")) for z in zone_items)
            first = zone_items[0]
            symbols = sorted({s for z in zone_items for s in z.get("symbols") or []})
            suspicions.append(Suspicion(
                key=f"discard_zone:{floor_id}", kind="discard_zone", title=f"{name}で拾う工区の外として読まなかった所",
                location={"floors": [name], "floor_id": floor_id},
                evidence=(f"拾う工区 {first.get('zone')}（境 {first.get('boundary')}）を選んで取り込んだので、境の向こうの"
                          f"通り芯 {first.get('edge')} より先の符号 {labels} 個・柱の交点 {cols} か所を AI に読ませていません"
                          + (f"（{'・'.join(symbols[:10])}{' ほか' if len(symbols) > 10 else ''}）" if symbols else "")
                          + "。境の向こうの 1 スパンは、取り合いの控除と按分のために読んでいます"),
                low_m2=None, high_m2=None, handling="notify", question="拾う工区はこのままで正しいですか",
                options=(Option("ok", "このままで正しい（拾う工区の外は拾わない）", resolves=True),
                         Option("reimport", "両方を拾う（拾う工区を両方にして、この階を取り込み直す）", resolves=False)),
                recommended="ok",
                fingerprint=fingerprint_of(["discard_zone", floor_id, str(first.get("zone")), labels, cols])))
        off_grid = sum(_int(e.get("column_answers_off_grid")) for e in items)
        walls_cut = sum(_int(e.get("walls_answer_cut")) for e in items)
        if off_grid or walls_cut:
            # AI の答えのうち、使えずに部材にしなかった柱と壁（C0 (3)・黙って捨てない）。量は不明なので聞く
            said = []
            if off_grid:
                places = sorted({p for e in items for p in e.get("column_answers_off_grid_at") or []})
                said.append(f"AI が答えた柱 {off_grid} 本は、通り芯の名前がその伏図の通り芯に無く、柱にしていません"
                            f"（{'・'.join(places[:10])}{' ほか' if len(places) > 10 else ''}）")
            if walls_cut:
                answered = sum(_int(e.get("walls_answered")) for e in items)
                said.append(f"AI が挙げた符号の書かれていない壁 {answered} 枚のうち、上限を超えた {walls_cut} 枚を読んでいません")
            suspicions.append(Suspicion(
                key=f"discard_answers:{floor_id}", kind="discard_answers", title=f"{name}で使えなかった AI の答え",
                location={"floors": [name], "floor_id": floor_id},
                evidence="。".join(said),
                low_m2=None, high_m2=None, handling="ask",
                question="図面と照合し、足りない柱・壁があれば部材の一覧で足してください。どう扱いますか",
                options=(Option("checked", "図面と照合した（足した・足りていた）", resolves=True),
                         Option("later", "あとで確かめる", resolves=False)),
                recommended=None,
                # 名前と枚数で作る（同じ柱の名前・同じ枚数なら、取り込み直しても答えた疑いを出し直さない）
                fingerprint=fingerprint_of(["discard_answers", floor_id,
                                            sorted({p for e in items for p in e.get("column_answers_off_grid_at") or []}),
                                            walls_cut])))
        flagged = [s for s in suspicions if s.location.get("floor_id") == floor_id]
        not_member = sum(_int(n) for e in items for fate in REASON_FATES
                         for n in ((e.get("symbol_fates") or {}).get(fate) or {}).values())
        detail = notes.get(floor_id) or ("知らせ " + "・".join(s.title for s in flagged) if flagged
                                         else "捨てた物の記録なし")
        stray = sum(_int(e.get("answers_outside_request")) for e in items)
        if stray:
            # 聞いていない番号・同じ番号の 2 つ目の答え。聞いた符号の行き先は別に数えるので、部材の抜けではない
            detail += f"（使わなかった AI の答え {stray} 件＝聞いていない番号か同じ番号の 2 つ目）"
        if omitted.get(floor_id):
            detail += (f"（記録の上限 {MAX_ENTRIES} 頁を超え、この階の古い頁 {omitted[floor_id]} 件の記録を外した。"
                       "取り込み直すと記録が戻る）")
        if not_member:
            # AI が部材でないと答えた（凡例・表・別の図の文字）・通り芯と同じ綴りの符号の語。本数の突き合わせで行き先ありに数えた
            detail += f"（部材でない理由の付いた符号の語 {not_member} 本は、本数の突き合わせで行き先ありに数えた）"
        checks.append(dict(watch="discards", label="黙って捨てない",
                           target=f"{name}（取込の記録 {len(items)} 頁）" if items else f"{name}（図面の文字の符号）",
                           result="suspect" if any(s.handling == "ask" for s in flagged) else "ok",
                           detail=detail))
    return suspicions, checks, explained, notes
