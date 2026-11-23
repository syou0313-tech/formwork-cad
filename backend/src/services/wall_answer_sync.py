"""壁の答えから作る壁の部材の段取り（段A の A-3 の前半・2026-11-19・計画 `docs/plans/2026-11-19-rules-first-plan.md`）。

人が答えた区間（案件の設定 ``wall_answers``）を、今の図面の壁の帯（案件の設定 ``drawing_words`` の頁ごとの
``wall_bands``）と取込の頁の対応（``page_frames``）で製品の区間の鍵に当て、`wall_sections.build_section` で 1 枚の壁＋
開口の値を出し、今ある「答えで作った壁」（``properties.wall_answer`` の印の付いた部材）と比べて、作る・直す・消す・
そのまま・触らないを決める。この模組は DB に触れない（決めるだけ）。DB へ入れるのは計算の流れの側（A-3 の後半）。

決め:
- 答えの区間を探すのは、答えの階を取込の対応の階に持つ頁だけ。同じ鍵が 2 頁以上で引ける時は、どちらの帯で作るかを
  推測せずに聞く（``many_pages``）。
- 今の区間の一覧に無い答えは ``unmatched`` に残す（取り込み直しで区間が変わっても答えは消さない・黙って捨てない）。
  ただし伏図に帯が無くても、答えの階の頁の製品の通りで区間が分かる時（2026-11-22 C5・軸組図にだけ描かれた垂壁など）は、
  答えに壁の厚さ（``thickness_mm``）があれば通り芯を厚さの中心にして作る。答えに厚さが無くても、その頁の注記の既定の壁
  （「壁は、W18とする」と壁リストの厚さ・2026-11-23 第 81 回）があればその厚さで作り、印に注記を残す。どちらも無ければ
  厚さを聞く（``no_band``。帯が区間の
  半分未満だけを覆う区間は、一部だけの壁かもしれないので ``short_band`` として覆う割合を添えて聞く）。
  図面の読み直し待ちの間で厚さの答えも無い時は、帯が読めていないだけかもしれないので前のまま ``unmatched``。
- 答えに壁の厚さがあれば、帯の区間でも帯の幅・壁リストの厚さより答えを優先する（厚さが決められない帯も作れる）。
- 作れない区間（`build_wall_from_answer` の聞く理由・製品の通りが無い等）は ``asks`` に理由の符号ごとに残す。
  ㎡の見込みの材料として、両端の通りの間の長さ（``span_m``）と階の高さ（``story_m``）を付ける（段A の A-5）。
- 箱を作る部材から、印の付いた部材を外す（自分が前に作った壁を「既にある壁」と数えて聞く側に倒さない）。
  印の無い壁（AI が読んだ壁・人が置いた壁）は既にある壁として残す（重なれば作らずに聞く＝二重に数えない）。
- 印の付いた部材のうち、人が鍵を掛けた（``is_locked``）・人が直した（``properties.human_modified``）・人が消した
  （``is_deleted``）物は触らず、その鍵の壁も作らない（``held``）。
- そのまま（``keep``）は、答えと作る値の指紋が印と同じで、今の部材の値・階・開口も作る値と同じ時だけ。違えば直す
  （周りの柱・梁が変わって内法が変わった時も直す＝次の計算で形がそろう）。答えが消えた・作れなくなった区間の部材は消す。
  ただし作った図面の記録が古い・無い間（読み直し待ち）は、答えが残っていれば消さずに据え置く（``stale``・2026-11-21 C1 (2)）。
"""
from __future__ import annotations

import hashlib
import json
import math
from typing import Any, Iterable, Mapping

from src.services.calculation_constants import SMALL_OPENING_THRESHOLD
from src.services.wall_answers import answer_key, answer_thickness_m, to_wall_answer
from src.services.wall_sections import (build_section, grid_section, member_boxes, section_keys, story_boxes,
                                        wall_section)

MARK = "wall_answer"
WALL_TYPE = "WAL"
VALUE_FIELDS = ("pos_x", "pos_y", "pos_z", "width", "depth", "height")
OPENING_FIELDS = ("offset_x", "offset_z", "width", "height")
SAME = 1e-4          # 部材の値の丸め（0.1mm）より小さい差は同じ値とみなす


def _float(value: Any) -> float | None:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _span(section: Any) -> float | None:
    """区間の両端の通りの間の長さ（m・区間が分からなければ None）"""
    if section is None:
        return None
    span = abs(float(section.end) - float(section.start))
    return round(span, 4) if math.isfinite(span) and span > 0 else None


def _story_height(levels: list[float], elevation: float) -> float | None:
    """その階の床から上の階の床までの高さ（m）。上の階が無ければ None（内法の高さの上限が分からない）"""
    above = [level for level in levels if level > elevation + SAME]
    return round(min(above) - elevation, 4) if above else None


def mark_of(member: Mapping[str, Any]) -> dict[str, Any] | None:
    props = member.get("properties")
    mark = props.get(MARK) if isinstance(props, Mapping) else None
    return dict(mark) if isinstance(mark, Mapping) and mark.get("key") else None


def _hold_reason(member: Mapping[str, Any]) -> str | None:
    raw = member.get("properties")
    props: Mapping[str, Any] = raw if isinstance(raw, Mapping) else {}
    if member.get("is_deleted"):
        return "deleted"
    if member.get("is_locked"):
        return "locked"
    if props.get("human_modified") in (True, "true"):
        return "human_modified"
    return None


def fingerprint(answer: Mapping[str, Any], values: Mapping[str, float], opening: Mapping[str, float] | None) -> str:
    """答えの中身（答えた人・時刻・送った端の順を除く）と作る値の指紋"""
    content = {k: v for k, v in answer.items() if k not in ("by", "at", "start", "end", "reason")}
    raw = json.dumps({"answer": content, "values": dict(values), "opening": dict(opening) if opening else None},
                     sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _same_values(member: Mapping[str, Any], floor_id: str, values: Mapping[str, float],
                 opening: Mapping[str, float] | None) -> bool:
    if str(member.get("floor_id")) != floor_id or member.get("type") != WALL_TYPE:
        return False
    for key in VALUE_FIELDS:
        got = _float(member.get(key))
        if got is None or abs(got - values[key]) > SAME:
            return False
    if "openings" in member:
        openings = list(member.get("openings") or [])
        if opening is None:
            return not openings
        if len(openings) != 1:
            return False
        for key in OPENING_FIELDS:
            got = _float(openings[0].get(key))
            if got is None or abs(got - opening[key]) > SAME:
                return False
    return True


def _band_rows(wall_record: Mapping[str, Any]) -> list[dict[str, Any]]:
    columns = wall_record.get("band_columns") or []
    return [dict(zip(columns, row)) for row in wall_record.get("bands") or [] if isinstance(row, (list, tuple))]


def section_index(records: Mapping[str, Mapping[str, Any]], frames: Mapping[str, Mapping[int, Mapping[str, Any]]],
                  floor_ids: Iterable[str], shorts: dict[str, float] | None = None,
                  ) -> tuple[dict[str, list[dict[str, Any]]], dict[str, int]]:
    """今の図面の記録の頁ごとの帯から、区間の鍵（`wall_answers.answer_key`）→ 帯と対応の一覧。
    使えなかった頁は理由ごとの数を返す（帯が無い頁は数えない）。shorts を渡すと、帯が区間の一部（半分未満）だけを覆う
    区間の鍵 → 覆う割合（一番大きい物）を入れる（2026-11-22 C5）"""
    floors = {str(f) for f in floor_ids}
    index: dict[str, list[dict[str, Any]]] = {}
    pages = {"used": 0, "no_frame": 0, "other_floor": 0, "no_fit": 0}
    for drawing_id in sorted(records):
        record = records[drawing_id] or {}
        for page_text in sorted((record.get("pages") or {}), key=lambda p: (len(str(p)), str(p))):
            entry = (record.get("pages") or {}).get(page_text)
            wall_record = entry.get("wall_bands") if isinstance(entry, Mapping) else None
            bands = _band_rows(wall_record) if isinstance(wall_record, Mapping) else []
            if not bands or not isinstance(wall_record, Mapping):
                continue
            try:
                page = int(page_text)
            except (TypeError, ValueError):
                continue
            frame = (frames.get(str(drawing_id)) or {}).get(page)
            if not frame or frame.get("source") != "import_grid":
                pages["no_frame"] += 1
                continue
            floor_id = str(frame.get("floor_id"))
            if floor_id not in floors:
                pages["other_floor"] += 1
                continue
            got = section_keys(bands, frame)
            if got["code"]:
                pages[got["code"]] = pages.get(got["code"], 0) + 1
                continue
            pages["used"] += 1
            if shorts is not None:
                for short in got["short"]:
                    short_key = answer_key(floor_id, *(str(short[k]).strip() for k in ("line", "start", "end")))
                    shorts[short_key] = max(float(short["share"]), shorts.get(short_key, 0.0))
            face = (wall_record.get("measures") or {}).get("wall_face") or {}
            for key in got["keys"]:
                line, start, end = (str(key[k]).strip() for k in ("line", "start", "end"))
                index.setdefault(answer_key(floor_id, line, start, end), []).append({
                    "drawing_id": str(drawing_id), "page": page, "frame": frame, "band": bands[key["band"]],
                    "line": line, "start": start, "end": end, "face_mm": _float(face.get("mm")),
                    "share": key["share"], "extent": key.get("extent"), "gap": key.get("gap")})
    return index, pages


# 伏図に壁の帯が無いが、製品の通りで区間が分かる答え（2026-11-22 C5）。厚さを答えれば通り芯の上に作る
NO_BAND = "no_band"
NO_BAND_REASON = "伏図にこの区間の壁の帯が無い（軸組図にだけ描かれた壁など）。壁の厚さを答えれば通り芯の上に作る"
SHORT_BAND = "short_band"
SHORT_BAND_REASON = ("伏図の壁の帯が区間の {share}% しか覆わない（区間の一部だけの壁か、帯の読み落としか）。区間全体の壁なら"
                     "壁の厚さを答えれば通り芯の上に作る。一部だけの壁は手で置く")


def _page_default_wall(records: Mapping[str, Mapping[str, Any]], drawing_id: str, page: Any) -> dict[str, Any] | None:
    """頁の図面の記録の注記の既定の壁（`wall_bands._default_wall`・{symbol, thickness_mm, source_text}）。厚さが正の数で
    なければ None（符号が壁リストに無い等・推測で埋めない）"""
    pages = (records.get(str(drawing_id)) or {}).get("pages") or {}
    entry = pages.get(str(page)) if isinstance(pages, Mapping) else None
    wall_record = entry.get("wall_bands") if isinstance(entry, Mapping) else None
    measures = wall_record.get("measures") if isinstance(wall_record, Mapping) else None
    default = measures.get("default_wall") if isinstance(measures, Mapping) else None
    if not isinstance(default, Mapping):
        return None
    value = default.get("thickness_mm")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or value <= 0:
        return None
    return {"symbol": default.get("symbol"), "thickness_mm": float(value), "source_text": default.get("source_text")}


def _grid_located(frames: Mapping[str, Mapping[int, Mapping[str, Any]]], floor_id: str,
                  answer: Mapping[str, Any]) -> list[dict[str, Any]]:
    """答えの階を取込の対応に持つ頁ごとに、製品の通りだけで区間を作る（厚さは仮の 1m・位置を見るだけ）。
    同じ位置の頁は 1 つにまとめる（同じ階の別の頁は同じ通りの図の座標を持つ）。位置が食い違えば 2 つ以上を返す"""
    out: list[dict[str, Any]] = []
    seen: set[tuple] = set()
    for drawing_id in sorted(frames, key=str):
        pages = frames[drawing_id] or {}
        for page in sorted(pages, key=lambda p: (len(str(p)), str(p))):
            frame = pages[page]
            if not frame or frame.get("source") != "import_grid" or str(frame.get("floor_id")) != floor_id:
                continue
            made = grid_section(frame, line_name=str(answer.get("line")), start_name=str(answer.get("start")),
                                end_name=str(answer.get("end")), thickness_m=1.0)
            section = made["section"]
            if section is None:
                continue
            where = (section.axis, round(section.line, 3), *sorted((round(section.start, 3), round(section.end, 3))))
            if where in seen:
                continue
            seen.add(where)
            out.append({"drawing_id": str(drawing_id), "page": page, "frame": frame, "made": made})
    return out


# 区間を作れない理由（wall_sections.wall_section の符号）の利用者の言葉。無い符号は通りの理由
SECTION_REASONS = {
    "no_model_grid": "区間の通りが製品の通りから取れない",
    "no_fit": "区間の通りが製品の通りから取れない",
    "thickness_ambiguous": "帯の幅が壁リストの 2 つの厚さの中ほどで、どちらの厚さの壁か決められない",
}


def plan_answered_walls(*, answers: Mapping[str, Mapping[str, Any]], elevations: Mapping[str, float],
                        members: list[Mapping[str, Any]], shifts: Mapping[str, float] | None,
                        records: Mapping[str, Mapping[str, Any]],
                        frames: Mapping[str, Mapping[int, Mapping[str, Any]]],
                        pending_drawings: Iterable[str] | None = None,
                        opening_threshold: float = SMALL_OPENING_THRESHOLD) -> dict[str, Any]:
    """答えの区間から作る壁と、今ある印の付いた部材の扱いを決める（決めは模組の説明）。

    answers: 保存した答え {鍵: 値}（`wall_answers.saved_answers`）。elevations: {階の id: 高さ m}。
    members: 案件の部材 {id, type, floor_id, width, depth, height, pos_x, pos_y, pos_z（階の高さからの値）, is_deleted,
    is_locked, properties, openings（印の付いた部材だけ要る・[{offset_x, offset_z, width, height}]）}。
    shifts: 最下階の柱の決めの延ばし（`column_shifts`）。records: 今の図面の記録 {図面の id: drawing_words の記録}
    （呼ぶ側が今の図面の物・壁の材料が今と同じ物に絞る）。frames: 取込の頁の対応 {図面の id: {頁: frame}}。
    opening_threshold: 案件の開口の下限（m²）。垂壁だけで作る時に、下の開口がこれを超えるかを見る（`build_wall_from_answer`）。
    pending_drawings: 案件にあるのに今の記録が無い図面の id（まだ読んでいない・読めなかった・壁の材料が古い＝読み直し待ち）。
    答えが残っていて今の記録のどこにも区間が無い（``unmatched``）印の付いた部材のうち、作った図面（印の ``drawing_id``。無い古い印は、読み直し待ちの
    図面が 1 つでもある時）が読み直し待ちの物は、消さずに据え置く（``stale``・2026-11-21 C1 (2)）。読み直し待ちの間は
    区間が変わったのか分からないので、その答えは ``unmatched`` に数えない。

    戻り値 {"create": [{key, floor_id, name, values, opening, mark}], "update": [{id, key, floor_id, values, opening,
    mark}], "delete": [{id, key, why}], "keep": [id], "held": [{id, key, why}], "asks": [{key, floor_id, code, reason, span_m, story_m[, cover][, pages]}],
    "covered": [{key, code, cover}]（印の無い既にある壁が答えの形を覆うので作らない区間・A-4）,
    "unmatched": [key], "stale": [{id, key, drawing_id}]（読み直し待ちで据え置いた部材）, "pages": {...},
    "skipped_members": {...}}。values は部材の列（pos_z は階の高さからの値）"""
    elevations = {str(k): float(v) for k, v in elevations.items() if _float(v) is not None}
    marked: dict[str, list[Mapping[str, Any]]] = {}
    others = []
    for member in members:
        mark = mark_of(member)
        if mark is None:
            others.append(member)
        else:
            marked.setdefault(str(mark["key"]), []).append(member)
    boxes, skipped = member_boxes(others, elevations, shifts or {})
    shorts: dict[str, float] = {}
    index, pages = section_index(records, frames, elevations, shorts)
    levels = sorted(set(elevations.values()))
    stories: dict[str, Any] = {}

    pending = {str(d) for d in pending_drawings or ()}
    out: dict[str, Any] = {"create": [], "update": [], "delete": [], "keep": [], "held": [], "asks": [],
                           "covered": [], "unmatched": [], "stale": [], "pages": pages, "skipped_members": skipped}
    desired: dict[str, dict[str, Any]] = {}
    held_keys: set[str] = set()
    covered_keys: set[str] = set()
    for key, group in marked.items():
        for member in group:
            why = _hold_reason(member)
            if why:
                out["held"].append({"id": str(member["id"]), "key": key, "why": why})
                held_keys.add(key)

    for key in sorted(answers):
        answer = answers[key]
        if key in held_keys:
            continue
        floor_id = str(answer.get("floor_id"))
        found = index.get(key) or []
        if floor_id not in elevations:
            out["unmatched"].append(key)
            continue
        elevation = elevations[floor_id]
        # 聞く区間の㎡の見込みの材料（段A の A-5）: 区間の両端の通りの間の長さ（柱の面の間＝内法の長さの上限）と、
        # 階の高さ（上の階の床まで＝内法の高さの上限）。分からない時は None（量は不明として数だけ残す）
        story_m = _story_height(levels, elevation)
        thickness = answer_thickness_m(answer)
        if not found:
            # 伏図に帯が無い区間（2026-11-22 C5）: 製品の通りで区間が分かれば、厚さの答えで通り芯の上に作る。
            # 厚さの答えが無ければ聞く（no_band）。区間が分からない・図面の読み直し待ちで厚さの答えも無い時は前のまま unmatched
            located = _grid_located(frames, floor_id, answer)
            if not located or (thickness is None and pending):
                out["unmatched"].append(key)
                continue
            if len(located) > 1:
                out["asks"].append({"key": key, "floor_id": floor_id, "code": "many_pages",
                                    "reason": "同じ区間の通りの位置が 2 頁以上で食い違う（どの頁で作るかを聞く）",
                                    "pages": [[g["drawing_id"], g["page"]] for g in located],
                                    "span_m": max(_span(g["made"]["section"]) or 0.0 for g in located) or None,
                                    "story_m": story_m})
                continue
            noted = None
            if thickness is None and (key not in shorts or answer.get("length_mm") is not None):
                # 厚さの答えが無くても、同じ頁の注記の既定の壁（「壁は、W18とする」と壁リストの厚さ）があれば、その厚さで
                # 作る（2026-11-23 第 81 回・決定 14。帯の一部だけの区間は一部だけの壁かもしれないので使わない。
                # 人が一部だけの壁の長さを答えた区間は、どこまでの壁かが決まったので使う・第 82 回）
                noted = _page_default_wall(records, located[0]["drawing_id"], located[0]["page"])
                if noted is not None:
                    thickness = float(noted["thickness_mm"]) / 1000.0
            if thickness is None:
                ask = {"key": key, "floor_id": floor_id, "code": NO_BAND, "reason": NO_BAND_REASON,
                       "span_m": _span(located[0]["made"]["section"]), "story_m": story_m}
                if key in shorts:
                    # 帯が区間の一部だけ（一部だけの壁か、帯の読み落としか）。区間全体の壁と決めつけずに聞く
                    ask.update(code=SHORT_BAND, share=shorts[key],
                               reason=SHORT_BAND_REASON.format(share=round(shorts[key] * 100)))
                out["asks"].append(ask)
                continue
            hit = {"drawing_id": located[0]["drawing_id"], "page": located[0]["page"], "band": {}, "face_mm": None,
                   "source": "grid", "default_wall": noted}
            made = grid_section(located[0]["frame"], line_name=str(answer.get("line")),
                                start_name=str(answer.get("start")), end_name=str(answer.get("end")),
                                thickness_m=thickness)
            found = [hit]
        if len(found) > 1:
            spans = [_span(wall_section(f["band"], f["frame"], line_name=f["line"], start_name=f["start"],
                                        end_name=f["end"])["section"]) for f in found]
            known = [s for s in spans if s is not None]
            out["asks"].append({"key": key, "floor_id": floor_id, "code": "many_pages",
                                "reason": "同じ区間が 2 頁以上の帯で引ける（どの頁で作るかを聞く）",
                                "pages": [[f["drawing_id"], f["page"]] for f in found],
                                "span_m": max(known) if known else None, "story_m": story_m})
            continue
        hit = found[0]
        if hit.get("source") != "grid":
            made = wall_section(hit["band"], hit["frame"], line_name=hit["line"], start_name=hit["start"],
                                end_name=hit["end"], extent=hit.get("extent"), gap=hit.get("gap"), thickness_m=thickness)
        if made["section"] is None:
            reason = SECTION_REASONS.get(made["code"], "区間の通りが製品の通りから取れない")
            out["asks"].append({"key": key, "floor_id": floor_id, "code": made["code"],
                                "reason": reason, "span_m": None, "story_m": story_m})
            continue
        if floor_id not in stories:
            stories[floor_id] = story_boxes(boxes, levels, elevation)
        # 区間の start の通り: 帯から作った区間は帯の順・通り芯の上に作った区間は答えの送った順（一部だけの壁の端に使う）
        start_name = str(hit["start"]) if hit.get("source") != "grid" else str(answer.get("start"))
        got = build_section(stories[floor_id], made["section"], to_wall_answer(answer, start_name),
                            place=hit["band"].get("place"),
                            grid_line=made["grid_line"], face_mm=hit["face_mm"], opening_threshold=opening_threshold)
        if got["status"] == "covered":
            # 既にある壁（印の無い壁）が答えの形を覆う → 作らない（二重に数えない・段A の A-4）
            out["covered"].append({"key": key, "code": got["code"], "cover": got["cover"]})
            covered_keys.add(key)
            continue
        if got["status"] != "build":
            ask = {"key": key, "floor_id": floor_id, "code": got.get("code"), "reason": got.get("reason"),
                   "span_m": _span(made["section"]), "story_m": story_m}
            if "cover" in got:
                ask["cover"] = got["cover"]
            if "tare_only" in got:
                ask["tare_only"] = got["tare_only"]      # 垂壁の部分だけでも作れなかった理由（聞く符号はもとのまま）
            if "koshi_only" in got:
                ask["koshi_only"] = got["koshi_only"]    # 腰壁の部分だけでも作れなかった理由（聞く符号はもとのまま）
            out["asks"].append(ask)
            continue
        values = {**{k: float(got["wall"][k]) for k in VALUE_FIELDS}}
        values["pos_z"] = round(values["pos_z"] - elevation, 4)
        opening = got["opening"]
        mark = {"key": key, "fingerprint": fingerprint(answer, values, opening),
                "drawing_id": hit["drawing_id"], "page": hit["page"], "inner": got["inner"],
                "koshi_datum": got["koshi_datum"], "openings_read": got["openings_read"]}
        if got.get("tare_only"):
            mark["tare_only"] = got["tare_only"]        # 垂壁の部分だけで作った（下の開口・端の種類・もとの聞く理由）
        if got.get("koshi_only"):
            mark["koshi_only"] = got["koshi_only"]      # 腰壁の部分だけで作った（上の開口・一番低い下端・もとの聞く理由）
        if got.get("bottom_steps"):
            mark["bottom_steps"] = got["bottom_steps"]  # 下の天端の段の上に一番低い天端から立てた（2026-11-23 第 89 回）
        if got.get("free_end"):
            mark["free_end"] = got["free_end"]          # 袖壁: 柱の無い端を帯の端で止めた（段A の 6）
        if got.get("range"):
            mark["range"] = got["range"]                # 一部だけの壁の答えの範囲で作った（2026-11-23 第 82 回）
        if got.get("joint_closed"):
            mark["joint_closed"] = got["joint_closed"]  # 端の柱の下を仕口の下端まで閉じた（2026-11-23 第 80 回）
        if hit.get("default_wall"):
            # 帯が無く、頁の注記の既定の壁の厚さで通り芯の上に作った（2026-11-23 第 81 回）
            mark["thickness_from"] = "default_wall_on_grid"
            mark["default_wall"] = hit["default_wall"]
        elif made.get("thickness_source") == "answer":
            # 帯が無く通り芯の上に作った（grid）・帯はあるが厚さは答えの値で作った（band）
            mark["thickness_from"] = "answer_on_grid" if hit.get("source") == "grid" else "answer"
        desired[key] = {"key": key, "floor_id": floor_id, "values": values, "opening": opening, "mark": mark,
                        "name": f"壁 {answer.get('line')} {answer.get('start')}-{answer.get('end')}"}
        if got.get("ends"):
            # 端の通りの名前ごとの物差し（`bay_faces` だけが読む。作る値・印には入れない）
            other = str(answer.get("end")) if start_name == str(answer.get("start")) else str(answer.get("start"))
            low, high = (start_name, other) if made["section"].start <= made["section"].end else (other, start_name)
            desired[key]["ends"] = {"grid": got["ends"]["grid"], low: got["ends"]["lo"], high: got["ends"]["hi"]}

    for key in sorted(marked):
        if key in held_keys:
            continue
        group = sorted(marked[key], key=lambda m: str(m["id"]))
        want = desired.pop(key, None)
        first, rest = group[0], group[1:]
        for member in rest:
            out["delete"].append({"id": str(member["id"]), "key": key, "why": "duplicate"})
        if want is None:
            made_from = (mark_of(first) or {}).get("drawing_id")
            waiting = str(made_from) in pending if made_from else bool(pending)
            if waiting and key in out["unmatched"]:
                # 作った図面の記録が古い・無い（読み直し待ち）で、今の記録のどこにも区間が無い → 消さずに据え置く。
                # 今の記録に区間があって作れない・既にある壁が覆う時は、前と同じく消す（据え置きと「作れない」の両方に
                # 数えない・2026-11-21 レビュー）。重複は上で消した
                out["stale"].append({"id": str(first["id"]), "key": key,
                                     "drawing_id": str(made_from) if made_from else None})
                out["unmatched"].remove(key)
                continue
            why = ("answer_removed" if key not in answers
                   else "covered_by_existing" if key in covered_keys else "cannot_build")
            out["delete"].append({"id": str(first["id"]), "key": key, "why": why})
            continue
        old = mark_of(first) or {}
        if old.get("fingerprint") == want["mark"]["fingerprint"] and _same_values(first, want["floor_id"],
                                                                                  want["values"], want["opening"]):
            out["keep"].append(str(first["id"]))
        else:
            out["update"].append({"id": str(first["id"]), **{k: want[k] for k in
                                                             ("key", "floor_id", "values", "opening", "mark", "name")}})
    out["create"] = [desired[key] for key in sorted(desired)]
    return out


def bay_faces(keys: Iterable[str], *, elevations: Mapping[str, float], members: list[Mapping[str, Any]],
              shifts: Mapping[str, float] | None, records: Mapping[str, Mapping[str, Any]],
              frames: Mapping[str, Mapping[int, Mapping[str, Any]]]) -> tuple[dict[str, Any], dict[str, str]]:
    """区間の鍵（`wall_answers.answer_key`）ごとに、軸組図の下書きの物差し `elevation_walls.BayFaces`（上の部材の下端〈その階の
    FL から mm〉・両端の柱の面の間 mm）を、答えから壁を作るのと同じ段取り（`plan_answered_walls`）で出す（2026-11-20・
    拾いこぼしを無くす 3 の 2 段目の (4)）。読むだけ。

    決め: 全高の答えを仮に置いて流し、作れた区間の内法（mark.inner の上端・長さ）から取る。壁の部材（WAL・答えで作った壁を
    含む）は渡さない（壁が区間を覆っても柱の面と梁の下端は同じ。覆うから測れない、にしない）。作れない区間は推測で埋めず、
    聞く理由の符号（``unmatched``＝今の帯の区間に無い・``many_pages``・`build_wall_from_answer` の符号）を返す。
    戻り値: ({鍵: BayFaces}, {鍵: 符号})"""
    from src.services.elevation_walls import BayFaces
    from src.services.wall_answers import SEP

    elevations = {str(k): float(v) for k, v in elevations.items() if _float(v) is not None}
    answers: dict[str, dict[str, Any]] = {}
    for key in keys:
        floor_id, line, start, end = key.split(SEP)
        answers[key] = {"floor_id": floor_id, "line": line, "start": start, "end": end, "kind": "full"}
    frame_only = [m for m in members if str(m.get("type")) != WALL_TYPE]
    plan = plan_answered_walls(answers=answers, elevations=elevations, members=frame_only, shifts=shifts,
                               records=records, frames=frames)
    faces: dict[str, Any] = {}
    for item in plan["create"]:
        inner = item["mark"]["inner"]
        ends = item.get("ends") or {}
        faces[item["key"]] = BayFaces(upper_mm=round((float(inner["top"]) - elevations[item["floor_id"]]) * 1000.0, 1),
                                      clear_mm=round(float(inner["length"]) * 1000.0, 1),
                                      grid_mm=round(float(ends["grid"]) * 1000.0, 1) if "grid" in ends else None,
                                      # 端の通りの名前 → その通りから柱の面までの内向きの長さ（mm）。柱の面で無い端は None
                                      faces_mm={name: (round(float(end["face"]) * 1000.0, 1) if end["column"] else None)
                                                for name, end in ends.items() if name != "grid"} or None)
    asks = {a["key"]: str(a["code"]) for a in plan["asks"]}
    asks.update({key: "unmatched" for key in plan["unmatched"]})
    for item in plan["covered"]:                 # 壁を渡さないので起きない。起きたら黙らずに符号で残す
        asks[item["key"]] = str(item["code"])
    return faces, asks
