"""取込で捨てた・飛ばした物の記録と、その疑い（黙って捨てない・計画の追記 9 の 2-1・2026-11-12）。

取込の 1 頁ごとに、床板にしなかった区画（梁で閉じない・階段や吹抜などの文字で飛ばした・符号が食い違った）の数と面積、
部材にならない符号、鉄骨として飛ばした符号、外した柱を、案件の設定の保護するキー import_discards に残す（小さく保つ）。
取込のたびにその頁の分を置き換え、階を入れ替える取込ではその階の分を消す（一括取込は階の最初の頁が入れ替え）。

見張りはこの記録から:
- 面積の物は床の網羅の材料にする（吹抜などとして飛ばした区画は「覆う側」に数え、根拠の文に件数と面積を書く）
- 部材にならない符号は人に聞く疑い（量は不明。読取確認で対象外にした符号・今は部材にある符号は出さない）
- 鉄骨として飛ばした符号と外した柱は、知らせる疑い（描き方の知識 7 の扱い。答えが無くても片付いた扱い）
"""
from __future__ import annotations

import re
import unicodedata

from typing import Any

from .core import Option, Suspicion, fingerprint_of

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


def entry_from(floor_id, drawing_id, page, reading: dict | None, warnings: list | None, at: str) -> dict | None:
    """1 頁の取込の記録。捨てた物が無ければ None"""
    r = reading or {}
    details = {w.get("code"): (w.get("detail") or {}) for w in warnings or [] if isinstance(w, dict)}
    steel = details.get("W_STEEL_MEMBERS_SKIPPED") or {}
    ended = details.get("W_COLUMNS_END_BELOW") or {}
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
    }
    has_content = any(entry[key] for key in ("open_regions", "void_bays", "conflict_bays", "unplaced_symbols",
                                             "steel", "columns_removed"))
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
    entry = entry_from(floor_id, drawing_id, page, reading, warnings, datetime.now(timezone.utc).isoformat())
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


# 符号の前後の括弧（取込は括弧つきの符号を「【FG1】」「≪FG1B≫」の文字のまま残す）。部材・対象外の印は括弧の無い符号なので、
# 外してから比べる（2026-11-13・括弧つきの梁。外さないと、部材がある符号・対象外にした符号がまた疑いに出る）
_EDGE_BRACKETS = re.compile(r"^[\[<【(〔〈≪《]+|[\]>】)〕〉≫》]+$")


def _key(symbol: str) -> str:
    from src.services.unplaced_labels import symbol_key
    return symbol_key(_EDGE_BRACKETS.sub("", unicodedata.normalize("NFKC", str(symbol or "")).strip()))


def discard_findings(entries: list[dict], floors: list[dict], members: list[dict],
                     dismissed: list[dict]) -> tuple[list[Suspicion], list[dict], dict[str, float], dict[str, str]]:
    """記録から、疑い・確かめた項目・階ごとの「覆う側に数える面積」（吹抜など）・階ごとの根拠の文を作る"""
    names = {str(f["id"]): str(f.get("name")) for f in floors}
    present: dict[str, set[str]] = {}
    for member in members:
        if member.get("name"):
            present.setdefault(str(member.get("floor_id")), set()).add(_key(str(member["name"])))
    dismissed_keys: dict[str, set[str]] = {}
    for item in dismissed:
        dismissed_keys.setdefault(str(item.get("floor_id")), set()).add(_key(str(item.get("symbol") or "")))
    by_floor: dict[str, list[dict]] = {}
    for entry in entries:
        if entry.get("floor_id") in names:   # 消した階の記録は使わない
            by_floor.setdefault(entry["floor_id"], []).append(entry)

    suspicions, checks, explained, notes = [], [], {}, {}
    for floor_id, items in sorted(by_floor.items(), key=lambda kv: names[kv[0]]):
        name = names[floor_id]
        total = {key: sum(_float(e.get(key)) if key.endswith("_m2") else _int(e.get(key)) for e in items)
                 for key in ("open_regions", "open_area_m2", "void_bays", "void_area_m2", "conflict_bays",
                             "conflict_area_m2", "steel", "columns_removed")}
        texts = sorted({t for e in items for t in e.get("void_texts") or []})[:MAX_NAMES]
        explained[floor_id] = total["void_area_m2"]
        parts = []
        if total["open_regions"]:
            parts.append(f"梁で閉じない区画 {total['open_regions']} 件 約 {total['open_area_m2']:,.0f}㎡（建物の外を含む）")
        if total["void_bays"]:
            parts.append(f"文字や AI の判断で床にしなかった区画 {total['void_bays']} 件 約 {total['void_area_m2']:,.0f}㎡"
                         + (f"（{'・'.join(texts[:5])}）" if texts else "") + "は覆う側に数えた")
        if total["conflict_bays"]:
            parts.append(f"符号が食い違って区画から作らなかった所 {total['conflict_bays']} 件 約 {total['conflict_area_m2']:,.0f}㎡")
        if parts:
            notes[floor_id] = "取込の記録: " + "・".join(parts)

        unplaced = sorted({s for e in items for s in e.get("unplaced_symbols") or []
                           if _key(s) not in dismissed_keys.get(floor_id, set())
                           and _key(s) not in present.get(floor_id, set())})
        if unplaced:
            listed = "・".join(unplaced[:10]) + (" ほか" if len(unplaced) > 10 else "")
            suspicions.append(Suspicion(
                key=f"discard_symbols:{floor_id}", kind="discard_symbols", title=f"{name}の部材にならない符号",
                location={"floors": [name], "floor_id": floor_id},
                evidence=f"取込で、図面に書かれた符号 {len(unplaced)} 件が部材になりませんでした（{listed}）",
                low_m2=None, high_m2=None, handling="ask",
                question="読取確認で、部材を足すか、理由を付けて対象外にしてください。どう扱いますか",
                options=(Option("checked", "読取確認で確かめた（足した・対象外にした）", resolves=True),
                         Option("separate", "別途（この見積に含めない）", resolves=True,
                                condition=f"{name}の符号 {listed} の部材は別途"),
                         Option("later", "あとで確かめる", resolves=False)),
                recommended=None, convention=10,
                fingerprint=fingerprint_of(["discard_symbols", floor_id, unplaced])))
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
        checks.append(dict(watch="discards", label="黙って捨てない", target=f"{name}（取込の記録 {len(items)} 頁）",
                           result="suspect" if any(s.handling == "ask" for s in flagged) else "ok",
                           detail=notes.get(floor_id) or ("知らせ " + "・".join(s.title for s in flagged) if flagged
                                                          else "捨てた物の記録なし")))
    return suspicions, checks, explained, notes
