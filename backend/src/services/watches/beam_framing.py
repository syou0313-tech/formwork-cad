"""大梁・基礎梁の架かり方の見張り（2026-11-28・決定 14 の (a)・優先表 3a）。

大梁・基礎梁は、通り芯の上（外す時は寄りの寸法を書く）で、支え（柱・壁・基礎）から支えへ架かる。これを満たさない
大梁・基礎梁は、両端が通りに付いているかに関係なく、必ず疑いとして階ごとに聞く。数量の列は書き換えない。

この見張りが埋める穴（2026-11-28 に秘書室が確かめた・計画 `docs/plans/2026-11-18-wall03-decisions.md` §29）:
- 見張り「梁の芯と通り芯」（off_grid_beams）は、両端が通りに付いた（from_grid・to_grid）梁だけを見る。AI の読んだ枠の
  位置のまま両端も外れて置かれた梁（実務の構造図一式の屋上の大梁 6 本・通り芯から 1.45m 外）は、その対象外で数にも残らない。
- つながりの見張り（connectivity）は、大梁が大梁に乗れば支えと数える。外れた梁どうしが端でつながると、どちらも疑わない。
- 手計算との一致では位置の誤りは見つからない（同じ位置で数えるため）。

見方:
1. 芯: 梁の芯（通る向きと直交する座標）が、その階の通り芯（grid_positions.load_grids）の一番近い物から 1cm を超えて離れて
   いれば「芯が通り芯から外れた」。取込が芯の通りを付けた梁・人が通り芯を指した梁・寄りの寸法を読んだ梁は外れていない
   とみる（off_grid_beams と同じ）。両端が通りに付き芯の通りが付かない梁は「梁の芯と通り芯」が聞くので、ここでは芯を
   見ない（二重に聞かない・数は「梁の芯と通り芯で見る」に残す）。その階・その向きに通り芯の位置が無い梁は「比べられない」と数える。
2. 支え: 梁の両端が、柱・壁（基礎梁は基礎・ピットも）の仕口にあるか。仕口は (i) 端が支えに届く（届く幅はつながりの
   見張りと同じ 20mm）か、(ii) 端が直交する梁に届き、その梁が支えに重なり、端から支えまでがその梁の幅の中（柱の位置で
   直交する梁の面で止めて描いた梁）。高さは、基礎梁は支えが上下 1m 以内なら同じ仕口とみる（基礎柱を読んでいない時、
   基礎梁の天端と 1 階の柱の下端は離れる）。大梁はつながりの見張りと同じ 20mm（2026-11-28 に岐阜の読み直しの写しで、(ii) と高さの扱いが無いと仕口の梁
   67 本を「梁に架かる」と誤って数えた）。端が支えの仕口に無く梁にだけ届けば「梁に架かる」。何にも届かない端は、
   つながりの見張りが聞く（その数を残す）。ただしつながりの見張りが確かめない短い梁（connectivity_min_span_m 未満）は、
   ここで「何にも届かない」として聞く。
小梁（BEM）と、符号の梁の字が小文字の b の基礎小梁・小梁（描き方の知識 35）は見ない（数は残す）。特定の案件の符号・
通りの名前・座標に合わせた分岐は持たない（決定 7）。
"""
from __future__ import annotations

import math
from typing import Any

from src.services.grid_positions import ALIGNED_TOLERANCE_M, Grids
from src.services.member_schedule_service import is_small_beam_symbol

from .connectivity import BEAM_TYPES, END_TOUCH_M, _ends
from .core import Option, Suspicion, fingerprint_of
from .floor_coverage import Box

KIND = "beam_framing"
LABEL = "大梁・基礎梁の架かり方"
TYPES = ("GIR", "FGB")
TYPE_NAMES = {"GIR": "大梁", "FGB": "基礎梁"}
# 支え（柱・壁・基礎）。梁（大梁・小梁・基礎梁）は支えに数えない
FRAME_SUPPORTS = {"GIR": ("COL", "WAL", "RWL", "PIT"), "FGB": ("COL", "WAL", "RWL", "FND", "PIT")}
VERTICAL_REACH_M = 1.0   # 基礎梁の支えを同じ仕口とみる上下の離れ（つながりの見張りの UPPER_GAP_M と同じ 1m）。大梁は 20mm
QUERY_REACH_M = 2.0      # 仕口の支えを探す、梁の外形からの広さ（直交する梁の幅より広く）
CONVENTION = 33
# 芯を見なかった・比べられなかった理由（確かめた項目に数を残す。黙って捨てない）
ASIDE_STATES = ("off_grid_watch", "pointed", "offset_read", "no_lines", "no_direction", "no_position")
# 芯が通り芯の上（またはほかの見張り・人の指示・寄りの寸法が受け持つ）とみる状態。比べられなかった梁は「架かる」に数えない
LINE_OK = ("on_line", "snapped", "pointed", "offset_read", "off_grid_watch")
MAX_LISTED = 12


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        return None
    return float(value)


def _direction(placement: dict, box: Box | None) -> str | None:
    """通る向き。部材の箱があれば長い辺（端を見る向きと同じ）、無ければ取込の読み"""
    if box is not None:
        dx, dy = box.x1 - box.x0, box.y1 - box.y0
        if abs(dx - dy) >= 1e-9:
            return "X" if dx > dy else "Y"
    return placement["direction"] if placement.get("direction") in ("X", "Y") else None


def _line_state(member: dict, placement: dict, reading: dict, box: Box | None, grids: Grids) -> tuple[str, dict]:
    """芯の状態と、外れた時の離れ・一番近い通り芯"""
    direction = _direction(placement, box)
    if direction is None:
        return "no_direction", {}
    across = "Y" if direction == "X" else "X"
    line_key, offset_key = ("grid_y", "offset_y_m") if across == "Y" else ("grid_x", "offset_x_m")
    has_ends = bool(_text(placement.get("from_grid")) and _text(placement.get("to_grid")))
    if placement.get("direction") == direction and has_ends and not _text(placement.get(line_key)):
        return "off_grid_watch", {}     # 見張り「梁の芯と通り芯」が見る梁
    if _text(placement.get(line_key)):
        return "snapped", {}            # 取込が芯の通りを付けた
    if reading.get("on_grid"):
        return "pointed", {}            # 人が通り芯を指した
    offset = _number(placement.get(offset_key))
    if offset is not None and abs(offset) > 0:
        return "offset_read", {}        # 寄りの寸法を読んだ
    here = _number(member.get("pos_y" if across == "Y" else "pos_x"))
    if here is None:
        return "no_position", {}
    lines = ((grids.get(str(member.get("floor_id"))) or {}).get(across) or {})
    if not lines:
        return "no_lines", {}
    label, coordinate = min(lines.items(), key=lambda item: (abs(item[1] - here), item[0]))
    distance = abs(coordinate - here)
    if distance <= ALIGNED_TOLERANCE_M:
        return "on_line", {}
    return "off_line", {"distance_m": round(distance, 3), "nearest": label}


def _touches(beam: Box, axis: str, end: float, other: Box, reach: float) -> bool:
    """端が other に届くか（通る向きに reach まで・直交の向きは重なる・高さは基礎梁は上下 VERTICAL_REACH_M、大梁は 20mm まで）"""
    lo, hi = (other.x0, other.x1) if axis == "x" else (other.y0, other.y1)
    if not lo - reach <= end <= hi + reach:
        return False
    cross = (min(beam.y1, other.y1) - max(beam.y0, other.y0)) if axis == "x" else \
        (min(beam.x1, other.x1) - max(beam.x0, other.x0))
    return cross > 0 and min(beam.z1, other.z1) - max(beam.z0, other.z0) >= -_vertical(beam)


def _vertical(beam: Box) -> float:
    return VERTICAL_REACH_M if beam.type == "FGB" else END_TOUCH_M


def _overlaps(a: Box, b: Box, reach: float) -> bool:
    return (min(a.x1, b.x1) - max(a.x0, b.x0) >= -END_TOUCH_M and min(a.y1, b.y1) - max(a.y0, b.y0) >= -END_TOUCH_M
            and min(a.z1, b.z1) - max(a.z0, b.z0) >= -reach)


def _at_support(beam: Box, axis: str, end: float, near: list[Box]) -> bool:
    """端が柱・壁・基礎の仕口にあるか（直接届く・直交する梁を介して、その梁の幅の中で届く）"""
    supports = [s for s in near if s.id != beam.id and s.type in FRAME_SUPPORTS[beam.type]]
    if any(_touches(beam, axis, end, s, END_TOUCH_M) for s in supports):
        return True
    for other in near:
        if other.id == beam.id or other.type not in BEAM_TYPES or not _touches(beam, axis, end, other, END_TOUCH_M):
            continue
        width = (other.x1 - other.x0) if axis == "x" else (other.y1 - other.y0)
        length = (other.y1 - other.y0) if axis == "x" else (other.x1 - other.x0)
        if length <= width:
            continue    # 直交する梁だけ（同じ向きに重なる梁は仕口でない）
        if any(_overlaps(other, s, _vertical(beam)) and _touches(beam, axis, end, s, width + END_TOUCH_M)
               for s in supports):
            return True
    return False


def framing_rows(members: list[dict], boxes: list[Box], grids: Grids,
                 min_span: float) -> tuple[list[dict], dict[str, int]]:
    """大梁・基礎梁を調べ、芯が通り芯から外れた物・端が支えに架からない物の行と、数。

    行: {id, floor_id, type, name, distance_m, nearest, beam_ends, none_ends}（distance_m は芯が外れた時だけ数）"""
    from shapely import STRtree, box as shape_box

    by_id = {b.id: b for b in boxes}
    tree = STRtree([shape_box(b.x0, b.y0, b.x1, b.y1) for b in boxes]) if boxes else None
    counts = {"checked": 0, "small_beam": 0, "framed": 0, "off_line": 0, "on_beam": 0, "short_free": 0,
              "free_ends_connectivity": 0, "no_box": 0, "off_grid_watch": 0, "no_lines": 0, "no_direction": 0,
              "no_position": 0, "pointed": 0, "offset_read": 0}
    rows: list[dict] = []
    for member in members:
        if member.get("type") not in TYPES:
            continue
        counts["checked"] += 1
        if is_small_beam_symbol(member.get("name")):
            counts["small_beam"] += 1
            continue
        reading = member.get("beam_reading") if isinstance(member.get("beam_reading"), dict) else {}
        placement = reading.get("placement") if isinstance(reading.get("placement"), dict) else {}
        box = by_id.get(str(member.get("id")))
        state, off = _line_state(member, placement, reading, box, grids)
        if state in ASIDE_STATES:
            counts[state] += 1
        beam_ends = none_ends = free_ends = 0
        if box is None:
            counts["no_box"] += 1
        else:
            near = [boxes[i] for i in tree.query(shape_box(box.x0 - QUERY_REACH_M, box.y0 - QUERY_REACH_M,
                                                           box.x1 + QUERY_REACH_M, box.y1 + QUERY_REACH_M)).tolist()]
            short = max(box.x1 - box.x0, box.y1 - box.y0) < min_span
            for axis, end in _ends(box):
                if _at_support(box, axis, end, near):
                    continue
                if any(o.id != box.id and o.type in BEAM_TYPES and _touches(box, axis, end, o, END_TOUCH_M)
                       for o in near):
                    beam_ends += 1          # 梁にしか届かない
                elif short:
                    none_ends += 1          # つながりの見張りが確かめない短い梁
                else:
                    free_ends += 1          # つながりの見張りが聞く
        counts["free_ends_connectivity"] += free_ends
        if state != "off_line" and not beam_ends and not none_ends:
            if box is not None and not free_ends and state in LINE_OK:
                counts["framed"] += 1
            continue
        counts["off_line"] += state == "off_line"
        counts["on_beam"] += bool(beam_ends)
        counts["short_free"] += bool(none_ends)
        rows.append(dict(id=str(member.get("id")), floor_id=str(member.get("floor_id")), type=member.get("type"),
                         name=str(member.get("name") or member.get("type") or ""),
                         distance_m=off.get("distance_m"), nearest=off.get("nearest"),
                         beam_ends=beam_ends, none_ends=none_ends))
    return rows, counts


def _why(row: dict) -> str:
    parts = []
    if row["distance_m"] is not None:
        parts.append(f"芯が {row['nearest']} 通りから {row['distance_m'] * 1000:,.0f}mm")
    if row["beam_ends"]:
        parts.append("両端が梁にだけ架かる" if row["beam_ends"] == 2 else "片端が梁にだけ架かる")
    if row["none_ends"]:
        parts.append("両端が何にも届かない" if row["none_ends"] == 2 else "片端が何にも届かない")
    return "・".join(parts)


def beam_framing(members: list[dict], floors: list[dict], boxes: list[Box], grids: Grids,
                 min_span: float) -> tuple[list[Suspicion], list[dict]]:
    """階ごとの疑い（聞く・量は不明）と、確かめた項目 1 行"""
    rows, counts = framing_rows(members, boxes, grids, min_span)
    base = dict(watch=KIND, label=LABEL, target=f"大梁・基礎梁 {counts['checked']} 本")
    aside = "、".join(text for text in (
        f"両端が通りに付き芯は見張り「梁の芯と通り芯」で見る {counts['off_grid_watch']} 本" if counts["off_grid_watch"] else "",
        f"人が通り芯を指した {counts['pointed']} 本" if counts["pointed"] else "",
        f"寄りの寸法を読んだ {counts['offset_read']} 本" if counts["offset_read"] else "",
        f"符号が小文字の b の基礎小梁・小梁 {counts['small_beam']} 本" if counts["small_beam"] else "",
        f"その階に通り芯の位置が無く芯を比べられない {counts['no_lines']} 本" if counts["no_lines"] else "",
        f"向き・位置が分からず芯を比べられない {counts['no_direction'] + counts['no_position']} 本"
        if counts["no_direction"] + counts["no_position"] else "",
        f"寸法が無く支えを確かめられない {counts['no_box']} 本" if counts["no_box"] else "",
        f"何にも届かない端 {counts['free_ends_connectivity']} か所はつながりの見張りが聞く"
        if counts["free_ends_connectivity"] else "") if text)
    aside = f"。{aside}" if aside else ""
    if not counts["checked"]:
        return [], [dict(base, result="skipped", detail="大梁・基礎梁が無い")]
    if not rows:
        result = "ok" if counts["framed"] else "skipped"
        return [], [dict(base, result=result,
                         detail=f"通り芯の上で柱・壁・基礎から架かる {counts['framed']} 本・外れた物は無い{aside}")]
    names = {str(f.get("id")): str(f.get("name") or "") for f in floors}
    elevations = {str(f.get("id")): _number(f.get("elevation")) or 0.0 for f in floors}
    by_floor: dict[str, list[dict]] = {}
    for row in rows:
        by_floor.setdefault(row["floor_id"], []).append(row)
    suspicions = []
    for floor_id in sorted(by_floor, key=lambda fid: (elevations.get(fid, 0.0), names.get(fid, ""), fid)):
        items = sorted(by_floor[floor_id], key=lambda r: (-(r["distance_m"] or 0.0), -r["beam_ends"] - r["none_ends"],
                                                          r["name"], r["id"]))
        floor = names.get(floor_id) or "階の名前なし"
        kinds = "・".join(f"{TYPE_NAMES[t]} {sum(1 for r in items if r['type'] == t)} 本"
                         for t in TYPES if any(r["type"] == t for r in items))
        off = sum(1 for r in items if r["distance_m"] is not None)
        hung = sum(1 for r in items if r["beam_ends"] or r["none_ends"])
        listed = "・".join(f"{r['name']}（{_why(r)}）" for r in items[:MAX_LISTED])
        more = f" ほか {len(items) - MAX_LISTED} 本" if len(items) > MAX_LISTED else ""
        suspicions.append(Suspicion(
            key=f"{KIND}:{floor_id}", kind=KIND,
            title=f"{floor}: 通り芯の上で柱・壁・基礎から架かっていない大梁・基礎梁 {len(items)} 本",
            location={"floor_id": floor_id, "floor": floor},
            evidence=(f"{floor}の{kinds}は、大梁・基礎梁なのに、芯が通り芯から外れている（{off} 本・寄りの寸法も読めていない）か、"
                      f"端が柱・壁・基礎でなく梁にしか架かっていない・何にも届いていない（{hung} 本）。"
                      "AI が読んだ位置のまま置かれた梁の疑いです。合計の型枠はほぼ変わらなくても、取り付く梁・床板・壁・柱との"
                      f"接続の控除が別の部材に付き、部材ごとの数量が変わります: {listed}{more}"),
            low_m2=None, high_m2=None, handling="ask",
            question=("図面で通り芯の上にあり柱から柱へ架かる梁なら、読取確認で梁の位置を直してください。"
                      "図面でも通り芯から外れている（寄りの寸法がある）・梁に架かる梁なら「図面のとおり」を選んでください"),
            options=(Option("as_is", "図面のとおり（寄りの寸法がある・梁に架かる梁）", resolves=True),
                     Option("fix", "読取確認で位置を直す", resolves=False)),
            recommended=None, convention=CONVENTION,
            amount_note="合計はほぼ変わらず、部材ごとの数量が変わる（量は直して再計算すると分かる）",
            details=tuple(f"{r['name']}（{TYPE_NAMES[r['type']]}・{_why(r)}）" for r in items),
            fingerprint=fingerprint_of([KIND, floor_id, sorted((r["id"], r["distance_m"], r["beam_ends"], r["none_ends"])
                                                               for r in items)])))
    detail = (f"外れた {len(rows)} 本（{len(by_floor)} 階・芯が通り芯から外れた {counts['off_line']} 本・"
              f"梁にだけ架かる {counts['on_beam']} 本・短くて何にも届かない {counts['short_free']} 本）・"
              f"通り芯の上で柱・壁・基礎から架かる {counts['framed']} 本{aside}")
    return suspicions, [dict(base, result="suspect", detail=detail)]
