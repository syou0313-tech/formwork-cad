"""7-4。床のコンクリート天端と、辺ごとの小口・梁側面を記録する。"""

from __future__ import annotations

from math import dist

from .s7_heights import (
    ABSOLUTE, BOTTOM, TOP, confirmation, confirmed, difference, fields, finite, make_record,
    record_refs, scope_values, usable,
)

STEP_MIN_MM = 20  # D51。案件設定で上書きできる。
FINISH_THICKNESS = "仕上げの厚さ_mm"
FINISH_LEVEL = "仕上げの高さ_1階基準_mm"
SIDE_HEIGHTS = "梁の側面の高さ_mm"
RISER_AREA = "立ち上がりの面積_mm2"
SIDE_CHECK = "側面と天端の差の照合"


def _thickness(row, name):
    value = usable(fields(row).get(name), row)
    return value if value is not None and value >= 0 else None


def floor_height(zone, reading, *, floor_datum=None, finish=None, slope=None):
    """6-5 の区画と結び付いた高さの記録を、高さ台帳の 1 行にする。"""
    original = usable(fields(reading).get(ABSOLUTE), reading)
    thickness = _thickness(zone, "厚さ_mm")
    if thickness == 0:
        thickness = None
    finish_thickness = _thickness(finish, FINISH_THICKNESS)
    basis = fields(reading).get("高さの種類")
    source = (reading or {}).get("出どころ") or "文字"
    top, converted, missing = None, False, []
    if original is None or basis not in ("仕上げ", "コンクリート天端"):
        reason = "区画のコンクリート天端が決まらない"
        missing.append(TOP)
    elif basis == "仕上げ" and finish_thickness is None:
        reason = "仕上げの高さだけが分かり、仕上げの厚さが決まらない"
        missing.append(FINISH_THICKNESS)
    else:
        converted = basis == "仕上げ"
        top = difference(original, finish_thickness) if converted else original
        if converted:
            source += "（仕上げの高さから直した）"
        reason = "仕上げの高さから仕上げの厚さを引いた" if converted else "コンクリート天端の記載を使った"
    if thickness is None:
        missing.append("厚さ_mm")
        reason += "。床の厚さが決まらず下端は未確定"
    scope = scope_values(zone)
    elevation = usable(fields(floor_datum).get(ABSOLUTE), floor_datum)
    if elevation is None or not scope["階識別子"]:
        missing.append(ABSOLUTE)
        reason += "。階の床の基準が決まらない"
    bottom = difference(top, thickness) if top is not None and thickness is not None else None
    if slope is None:
        slope = fields(zone).get("勾配") is True
    value = {**scope, "区画": zone["番号"], TOP: top, BOTTOM: bottom, "厚さ_mm": thickness,
             FINISH_LEVEL: original if basis == "仕上げ" else None, FINISH_THICKNESS: finish_thickness,
             "勾配": slope, "床の高さ_1階基準_mm": elevation,
             "天端の床からの高さ_mm": difference(top, elevation) if top is not None and elevation is not None else None,
             "下端の床からの高さ_mm": difference(bottom, elevation) if bottom is not None and elevation is not None else None}
    sources = [zone, reading, *([finish] if converted else []), *([floor_datum] if floor_datum else [])]
    refs = record_refs([zone, reading, finish, floor_datum])
    if not missing and not confirmed(sources):
        reason += "。仮の入力を引き継いだ"
    state = "確定" if not missing and confirmed(sources) else "仮" if original is not None else "不明"
    q = confirmation(zone, "7-4", reason, fields_to_enter=missing, refs=refs, division="床") if missing else None
    return make_record(f"{zone['番号']}-S7-floor", "7-4", "区画の床の高さ", value, state, source,
                       ("D30", "D51", "D9"), reason, anchor=reading or zone,
                       refs=refs, question=q["番号"] if q else None), q


def _length(edge):
    if isinstance(edge, (list, tuple)) and len(edge) == 2 and all(
        isinstance(point, (tuple, list)) and len(point) == 2 and all(finite(x) for x in point)
        for point in edge
    ):
        length = dist(*edge)
        if finite(length) and length > 0:
            return length
    return None


def _at_edge(floor, edge_top):
    value = fields(floor)
    if value.get("勾配") is True:
        thickness = _thickness(floor, "厚さ_mm")
        return (edge_top, difference(edge_top, thickness) if edge_top is not None and thickness is not None else None)
    return tuple(usable(value.get(key), floor) for key in (TOP, BOTTOM))


def floor_edge(edge, left, right, *, beam=None, step_min_mm=STEP_MIN_MM, section_exhausted=False,
               section_step=None):
    """両側の区画を渡す。梁の接触番号は梁の高さの記録番号か、その根拠番号。"""
    if not finite(step_min_mm) or step_min_mm < 0:
        raise ValueError("段差の下限は 0 以上の実寸 mm です")
    raw = fields(edge)
    points, contact = raw.get("辺"), raw.get("接する物")
    length = _length(points)
    edge_heights = raw.get("両側の辺の天端_1階基準_mm")
    if not isinstance(edge_heights, (list, tuple)) or len(edge_heights) != 2:
        edge_heights = (None, None)
    tops, bottoms = zip(*(_at_edge(floor, usable(height, edge))
                          for floor, height in zip((left, right), edge_heights)))
    slope = any(fields(row).get("勾配") is True for row in (left, right))
    level_gap = abs(difference(*tops)) if not slope and None not in tops else None
    observed = usable(fields(section_step).get("段差_mm"), section_step)
    if observed is not None and observed < 0:
        observed = None
    marked = raw.get("段差の記号あり") is True
    ambiguous_gap = level_gap is None or marked and level_gap == 0
    used_section = ambiguous_gap and observed is not None and not slope
    step = observed if used_section else None if ambiguous_gap else level_gap
    finish_source = None
    if step is None and marked and not slope and section_exhausted:
        for name, source in ((FINISH_THICKNESS, "仕上げの厚さの差"), (FINISH_LEVEL, "仕上げの高さの差")):
            a, b = (fields(floor).get(name) for floor in (left, right))
            if finite(a) and finite(b):
                step, finish_source = abs(difference(a, b)), source
                break

    step = step if step is None or step >= step_min_mm else 0
    refs = record_refs([edge, left, right, beam, section_step])
    value = {**scope_values(edge), "辺": points, "辺_mm": points, "接する物": contact,
             "両側の区画": [fields(floor).get("区画") for floor in (left, right)],
             "辺の長さ_mm": length, "段差_mm": step, SIDE_HEIGHTS: None, SIDE_CHECK: None,
             RISER_AREA: None, "扱い": "未確定"}
    value.update({name: raw[name] for name in ("段差の記号あり", "高さ断面の記録", "段差の記録", "辺の食い違い",
                                              "高さ断面の候補", "片側だけに床がある", "床の外縁")
                  if name in raw})
    beam_matches = beam is not None and (contact == beam["番号"] or contact in beam.get("頼った値", ()))
    reason, verified = None, False
    if raw.get("床の外縁"):
        value.update({"扱い": "床の外縁", "段差_mm": None})
        verified = length is not None
    elif beam_matches:
        top = usable(fields(beam).get(TOP), beam)
        sides = [difference(top, bottom) if top is not None and bottom is not None else None for bottom in bottoms]
        value.update({SIDE_HEIGHTS: sides, "扱い": "梁の側面"})
        if raw.get("片側だけに床がある") and sum(finite(side) and side >= 0 for side in sides) == 1:
            verified = True
        elif None in sides or any(side < 0 for side in sides):
            reason = "辺の梁天端か両側の床下端が決まらないか、床下端が梁天端より高い"
        elif None in tops:
            reason = "両側の床の天端が決まらず、梁の側面の差を照合できない"
        else:
            check = difference(sides[1], sides[0]) == difference(tops[0], tops[1])
            value[SIDE_CHECK] = check
            verified = check
            if not check:
                reason = "梁の両側の側面の差と床の天端の差が合わない"
    elif contact != "小口" or beam is not None:
        reason = "辺の接する物を確かめられない"
    elif slope:
        value["扱い"] = "勾配"
        verified = True
    elif step is None:
        reason = "隣り合う区画の天端か段差の寸法が決まらない"
    elif step > 0 and length is None:
        reason = "段差のある辺の長さが決まらない"
    else:
        value["扱い"] = "床の小口" if step > 0 else "段差なし"
        if step > 0:
            value[RISER_AREA] = step * length
        verified = finish_source is None

    if finish_source:
        reason = f"断面で段差が決まらず、{finish_source}を仮に使った"
    needs_section = ambiguous_gap and not used_section and not slope and marked and not section_exhausted
    if needs_section:
        value["戻す手"] = "7-2"
        reason = "段差の記号があり、断面で寸法を確かめる"
    section_mismatch = level_gap is not None and observed is not None and level_gap != observed
    if section_mismatch:
        reason = "区画の天端の差と断面の段差が合わない"
        verified = False
    if raw.get("辺の食い違い"):
        reason = "同じ床の辺の観測が食い違う"
        verified = False

    zones = [floor for floor in (left, right) if floor] if raw.get("床の外縁") or raw.get("片側だけに床がある") else [left, right]
    sources = [edge, *zones, *([beam] if beam_matches else []), *([section_step] if used_section else [])]
    state = "確定" if verified and confirmed(sources) and not needs_section else "仮"
    source = finish_source or ("断面" if used_section else "線")
    q = None
    if reason and not needs_section:
        q = confirmation(edge, "7-4", reason, fields_to_enter=("段差_mm",),
                         refs=refs, division="床", candidates=([{"段差_mm": step}] if step is not None else ()))
    elif not reason:
        reason = "辺に接する物と両側の高さを照らした" if state == "確定" else "仮の入力を引き継いだ"
    check = "通らない" if value[SIDE_CHECK] is False or section_mismatch else None
    row = make_record(f"{edge['番号']}-S7-step", "7-4", "床の辺の高さ", value, state,
                      source, ("D36", "D51", "D9"), reason, anchor=edge, refs=refs,
                      question=q["番号"] if q else None, check=check)
    by_zone = raw.get("区画側の辺_mm") or {}
    row["辺ごとの接する物"] = [
        {"辺": by_zone[number], "接する物": contact or "不明", "区画": number}
        for number in value["両側の区画"] if number in by_zone
    ] or [{"辺": points, "接する物": contact or "不明"}]
    return row, q
