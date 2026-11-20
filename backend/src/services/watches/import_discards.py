"""取込で捨てた・飛ばした物の記録と、その疑い（黙って捨てない・計画の追記 9 の 2-1・2026-11-12）。

取込の 1 頁ごとに、床板にしなかった区画（梁で閉じない・階段や吹抜などの文字で飛ばした・符号が食い違った）の数と面積、
部材にならない符号、鉄骨として飛ばした符号、外した柱を、案件の設定の保護するキー import_discards に残す（小さく保つ）。
取込のたびにその頁の分を置き換え、階を入れ替える取込ではその階の分を消す（一括取込は階の最初の頁が入れ替え）。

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

from .core import Option, Suspicion, amount_number, fingerprint_of

SETTING_DISCARDS = "import_discards"
MAX_ENTRIES = 300
MAX_NAMES = 20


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
    has_content = any(entry[key] for key in ("open_regions", "void_bays", "conflict_bays", "unplaced_symbols",
                                             "steel", "columns_removed", "skipped_floors", "odd_symbols"))
    return entry if has_content else None


def saved_entries(settings: dict | None) -> list[dict]:
    raw = (settings or {}).get(SETTING_DISCARDS)
    return [e for e in raw if isinstance(e, dict) and isinstance(e.get("floor_id"), str)] if isinstance(raw, list) else []


async def record_page(db, project_id, floor_id, drawing_id, page, mode: str, reading: dict | None,
                      warnings: list | None) -> dict | None:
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
    if mode == "replace":
        entries = [e for e in entries if e.get("floor_id") != floor]
    else:
        entries = [e for e in entries
                   if not (e.get("floor_id") == floor and e.get("drawing_id") == drawing and e.get("page") == number)]
    skipped = await skipped_floors_of_page(db, before, floor_id, drawing_id, number)
    entry = entry_from(floor_id, drawing_id, page, reading, warnings, datetime.now(timezone.utc).isoformat(), skipped)
    if entry:
        entries.append(entry)
    settings = dict(before)
    if entries:
        settings[SETTING_DISCARDS] = entries[-MAX_ENTRIES:]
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
            if "伏図" not in title or not entry.get("plan_extras"):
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


def discard_findings(entries: list[dict], floors: list[dict], members: list[dict],
                     dismissed: list[dict], page_symbols: dict[str, dict[str, dict]] | None = None,
                     ) -> tuple[list[Suspicion], list[dict], dict[str, float], dict[str, str]]:
    """記録から、疑い・確かめた項目・階ごとの「覆う側に数える面積」（吹抜など）・階ごとの根拠の文を作る。

    page_symbols: 図面の文字の記録の伏図の符号（page_symbol_candidates）。その階に部材が 0 本の符号を、取込の記録の
    部材にならない符号と合わせて 1 つの疑いにする（取込の記録の無い階でも聞く）"""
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
    dismissed_keys: dict[str, set[str]] = {}
    for item in dismissed:
        dismissed_keys.setdefault(str(item.get("floor_id")), set()).add(_key(str(item.get("symbol") or "")))
    by_floor: dict[str, list[dict]] = {}
    for entry in entries:
        if entry.get("floor_id") in names:   # 消した階の記録は使わない
            by_floor.setdefault(entry["floor_id"], []).append(entry)
    # 図面の文字の符号で、その階に部材が 0 本の物（取込の記録の無い階も）
    words_missing: dict[str, dict[str, dict]] = {}
    for floor_id, symbols in (page_symbols or {}).items():
        if floor_id not in names:
            continue
        for symbol, item in symbols.items():
            key = _key(symbol)
            if key in present.get(floor_id, set()) or key in dismissed_keys.get(floor_id, set()):
                continue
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
        if words_missing.get(floor_id):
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
        if unplaced or from_words or odd_count:
            named = [*unplaced, *from_words, *odd_texts]
            listed = "・".join(named[:10]) + (" ほか" if len(named) > 10 else "")
            said = []
            if unplaced:
                said.append(f"取込で、図面に書かれた符号 {len(unplaced)} 件が部材になりませんでした"
                            f"（{'・'.join(unplaced[:10])}{' ほか' if len(unplaced) > 10 else ''}）")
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
            if odd_count:
                reasons: dict[str, int] = {}
                for e in items:
                    for reason, n in (e.get("odd_symbol_reasons") or {}).items():
                        reasons[reason] = reasons.get(reason, 0) + _int(n)
                reason_text = "・".join(f"{ODD_REASON_TEXT.get(k, k)} {n} 件" for k, n in sorted(reasons.items()))
                said.append(f"符号の表の符号を含むのに、書き方が符号の形に合わず読まなかった語 {odd_count} 件"
                            f"（{'・'.join(odd_texts[:10])}{' ほか' if len(odd_texts) > 10 else ''}。{reason_text}）")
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
                                           + ([odd_texts] if odd_texts else []))))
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
        flagged = [s for s in suspicions if s.location.get("floor_id") == floor_id]
        checks.append(dict(watch="discards", label="黙って捨てない",
                           target=f"{name}（取込の記録 {len(items)} 頁）" if items else f"{name}（図面の文字の符号）",
                           result="suspect" if any(s.handling == "ask" for s in flagged) else "ok",
                           detail=notes.get(floor_id) or ("知らせ " + "・".join(s.title for s in flagged) if flagged
                                                          else "捨てた物の記録なし")))
    return suspicions, checks, explained, notes
