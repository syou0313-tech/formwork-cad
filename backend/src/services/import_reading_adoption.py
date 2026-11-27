"""AI の読取を、人が打ち直さなくても使える形で部材へ渡す（2026-11-07）。

ここで採用した値は確定ではない。部材は未確認のまま登録され、原記録（ai_extracted）も残る。
"""
from __future__ import annotations

import copy
import math
from typing import Any, Callable

BEAM_TYPES = ("GIR", "BEM", "FGB")
LINE_TYPES = BEAM_TYPES + ("WAL",)
POINT_TYPES = ("COL", "FND")
_SPAN_TOLERANCE_M = 0.001


def _positive(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) and number > 0 else None


def _finite(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def adopt_basis_candidate(member: dict, basis: str | None) -> None:
    """案件の拾い基準に合う候補を、寸法と天端の初期値にする。

    施工寸法の候補に無い項目は増打が無いので構造寸法の値を使う。構造基準の案件で構造寸法が
    読めていない項目は施工寸法で埋めない（別の寸法を混ぜない）。
    """
    evidence = member.get("input_evidence") or {}
    candidates = [c for c in evidence.get("dimension_candidates") or [] if isinstance(c, dict)]
    chosen = next((c for c in candidates if c.get("basis") == basis), None)
    design = next((c for c in candidates if c.get("basis") == "design"), None)
    sources = [c for c in (chosen, design if basis == "shop" else None) if c]
    if not sources:
        return
    for key in ("width", "depth", "height"):
        value = next((_positive(c.get(key)) for c in sources if _positive(c.get(key))), None)
        if value is not None:
            member[key] = value
    top = next((_finite(c.get("top_m")) for c in sources if _finite(c.get("top_m")) is not None), None)
    if top is not None:
        member["_adopted_top"] = top


def center_from_adopted_top(member: dict, evidence: dict, height: float) -> float | None:
    """採用した候補の天端から中心の高さを出す。基準が階からの相対と読めている時だけ。"""
    top = member.get("_adopted_top")
    if top is None or height <= 0 or (evidence.get("level") or {}).get("datum") != "floor":
        return None
    return float(top) - height / 2


def apply_span_from_length(member: dict) -> None:
    """通り芯の組で長さが決まらない梁・壁へ、読んだ長さを入れる。

    梁せいを長さとして使わない。長さが読めていなければ入力不足にして計算対象から外す。
    """
    kind = member.get("type")
    length = _positive(member.get("length_m"))
    direction = member.get("direction")
    if kind == "WAL" and length is None:
        return  # 壁の長さは従来どおり depth で受ける（薄い方が厚さ）
    section_b = _positive(member.get("width"))
    if kind == "WAL":
        dims = [v for v in (_positive(member.get("width")), _positive(member.get("depth"))) if v]
        section_b = min(dims) if dims else None
    else:
        height = _positive(member.get("height")) or _positive(member.get("depth"))
        if height:
            member["height"] = height
    if direction == "X" and length:
        member["width"], member["depth"] = length, section_b
    elif direction == "Y" and length:
        member["width"], member["depth"] = section_b, length
    else:
        member["width"], member["depth"] = section_b, 0.0
        evidence = member.get("input_evidence")
        if not isinstance(evidence, dict):
            evidence = member["input_evidence"] = {}
        fields = evidence.setdefault("unresolved_fields", [])
        for field in ("length",) if direction in ("X", "Y") else ("length", "direction"):
            if field not in fields:
                fields.append(field)
    if not length or not section_b or direction not in ("X", "Y"):
        confidence = _finite(member.get("confidence"))
        member["confidence"] = min(0.5 if confidence is None else confidence, 0.5)


def anchor_grid_position(members: list[dict], x_position: Callable[[Any], float | None],
                         y_position: Callable[[Any], float | None]) -> tuple[float | None, float | None]:
    """アンカー部材の通り芯の座標。読めなければ None（相対座標は AI の値のまま）。"""
    anchor = next((m for m in members if m.get("is_anchor")), None)
    placement = ((anchor or {}).get("input_evidence") or {}).get("placement") or {}
    return x_position(placement.get("grid_x")), y_position(placement.get("grid_y"))


def relative_from_grid(member: dict, anchor_x: float | None, anchor_y: float | None,
                       x_position: Callable[[Any], float | None],
                       y_position: Callable[[Any], float | None]) -> None:
    """通り芯で決まる位置は AI の算術でなく通り芯から出す。"""
    if member.get("is_anchor"):
        return
    placement = (member.get("input_evidence") or {}).get("placement") or {}
    kind, direction = member.get("type"), member.get("direction")
    # 通り芯の交点に立つ部材は両方向、線の部材は直交方向だけ通り芯で決まる。
    # 床や、片端が自由な梁の長さ方向は、AI の読んだ部材の中心を動かさない
    grid_x = kind in POINT_TYPES or (kind in LINE_TYPES and direction == "Y")
    grid_y = kind in POINT_TYPES or (kind in LINE_TYPES and direction == "X")
    if anchor_x is not None:
        x = member.get("_center_x")
        x = x if x is not None else (x_position(placement.get("grid_x")) if grid_x else None)
        if x is not None:
            member["relative_x"] = round(float(x) - anchor_x, 6)
    if anchor_y is not None:
        y = member.get("_center_y")
        y = y if y is not None else (y_position(placement.get("grid_y")) if grid_y else None)
        if y is not None:
            member["relative_y"] = round(float(y) - anchor_y, 6)


def placement_offsets(member: dict) -> tuple[float, float]:
    """読めた偏心。読めていない偏心は 0（未解決の印は別に残る）。"""
    placement = (member.get("input_evidence") or {}).get("placement") or {}
    return _finite(placement.get("offset_x_m")) or 0.0, _finite(placement.get("offset_y_m")) or 0.0


def split_variable_members(members: list[dict],
                           grid_position: Callable[[Any, Any], float | None]) -> list[dict]:
    """高さが区間で変わる梁を、読めた区間ごとの部材に分ける。

    高さは区間の始点と終点の平均なので、台形の側面積と体積に一致する。
    区間が通り芯の間を過不足なく覆わなければ分けず、今までどおり入力不足にする。
    """
    result: list[dict] = []
    for member in members:
        pieces = _split_one(member, grid_position)
        result.extend(pieces if pieces else [member])
    return result


def _split_one(member: dict, grid_position: Callable[[Any, Any], float | None]) -> list[dict] | None:
    if member.get("type") not in BEAM_TYPES or member.get("direction") not in ("X", "Y"):
        return None
    evidence = member.get("input_evidence") or {}
    variable = evidence.get("variable_height")
    segments = variable.get("segments") if isinstance(variable, dict) else None
    if not segments:
        return None
    start = grid_position(member.get("from_grid"), member.get("direction"))
    end = grid_position(member.get("to_grid"), member.get("direction"))
    if start is None or end is None or start == end:
        return None
    sign = 1.0 if end > start else -1.0
    span = abs(end - start)
    previous = 0.0
    for segment in segments:
        begin, stop = _finite(segment.get("start_m")), _finite(segment.get("end_m"))
        if (begin is None or stop is None or stop <= begin
                or abs(begin - previous) > _SPAN_TOLERANCE_M
                or not _positive(segment.get("start_height_m"))
                or not _positive(segment.get("end_height_m"))):
            return None
        previous = stop
    if abs(previous - span) > _SPAN_TOLERANCE_M:
        return None

    axis_center = "_center_x" if member["direction"] == "X" else "_center_y"
    bbox = member.get("bbox_2d")
    pieces = []
    for index, segment in enumerate(segments):
        piece = copy.deepcopy(member)
        begin, stop = float(segment["start_m"]), float(segment["end_m"])
        height = (float(segment["start_height_m"]) + float(segment["end_height_m"])) / 2
        tops = [_finite(segment.get(key)) for key in ("start_top_m", "end_top_m")]
        top = sum(tops) / 2 if all(value is not None for value in tops) else None
        piece["length_m"] = round(stop - begin, 6)
        piece[axis_center] = round(start + sign * (begin + stop) / 2, 6)
        # アンカーの通り芯が読めない時も、区間どうしが同じ位置に重ならないようにする
        relative_key = "relative_x" if member["direction"] == "X" else "relative_y"
        whole_center = _finite(member.get(relative_key))
        if whole_center is not None:
            piece[relative_key] = round(whole_center + sign * ((begin + stop) / 2 - span / 2), 6)
        piece["from_grid"], piece["to_grid"] = None, None
        piece["height"], piece["depth"] = height, height
        piece_evidence = piece["input_evidence"]
        piece_evidence["variable_height"] = None
        piece_evidence["split_from_variable_height"] = {**variable, "segment_index": index}
        piece_evidence["unresolved_fields"] = [
            field for field in piece_evidence.get("unresolved_fields") or []
            if field not in ("height", "variable_height", "level", "level.value_m")
        ]
        # 高さが場所で変わると読まれた候補（高さが空の候補）へ区間の値を入れる。
        # 高さが 1 つに読めている候補（構造寸法など）はそのまま残す
        for candidate in piece_evidence.get("dimension_candidates") or []:
            if isinstance(candidate, dict) and _positive(candidate.get("height")) is None:
                candidate["height"], candidate["depth"] = height, height
                candidate["top_m"] = top
        if top is not None:
            piece_evidence.setdefault("level", {})["value_m"] = top
            piece["_adopted_top"] = top
        if isinstance(bbox, list) and len(bbox) == 4 and span > 0:
            low, high = (0, 2) if member["direction"] == "X" else (1, 3)
            fraction = [begin / span, stop / span] if sign > 0 else [1 - stop / span, 1 - begin / span]
            if member["direction"] == "Y":
                fraction = [1 - fraction[1], 1 - fraction[0]]  # 画像の y は北が小さい
            piece_box = list(bbox)
            size = bbox[high] - bbox[low]
            piece_box[low] = round(bbox[low] + size * fraction[0], 6)
            piece_box[high] = round(bbox[low] + size * fraction[1], 6)
            piece["bbox_2d"] = piece_box
        pieces.append(piece)
    return pieces


def unplaced_mark(member: dict, pos_x: float, pos_y: float) -> dict | None:
    """位置を読めないまま仮に置いた部材の印（2026-11-28・優先表 順 0 の ②）。読めなかった向きと、仮に置いた位置。

    アンカー以外で、アンカーからの相対の位置（relative_x・relative_y）が通り芯でも AI の読みでも決まらなかった向きを残す。
    取込は列を 0（または通り芯の座標系の中心）で埋めるので、列の値だけでは「読めた 0」と見分けられない。計算の入口
    （value_sources.unplaced_positions）がこの印を読んで、その部材を計算から外す。両方読めた・アンカーなら None
    """
    if member.get("is_anchor"):
        return None
    axes = [axis for axis in ("x", "y") if member.get(f"relative_{axis}") is None]
    return {"axes": axes, "pos_x": pos_x, "pos_y": pos_y} if axes else None
