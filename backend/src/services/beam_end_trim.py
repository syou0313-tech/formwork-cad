"""梁の端が何にも載っていない時、最後に横切った支えで止める（ER-DRW-37・決定 28 の続き・板 T-D2 の (3)）。

伏図の梁の端は、柱・壁・直交する梁（支え）のどれかに取り付く。符号の文字から両端を決められなかった梁
（小梁・寄りの基礎小梁など）は、AI が読んだ線の端をそのまま使うので、端が当たる梁を越えて隣の区画まで
延びることがある（読みの誤り）。ここでは、通り芯に付かなかった端だけを見て:

1. 端から BEAM_END_SUPPORT_REACH_M の内に支え（柱・壁・直交する梁）があれば、そのまま（読みどおり）。
2. 無く、梁の線が途中で直交する支えを横切っていれば、端に一番近い横切った支えの芯で止める（読んだ端は残す）。
3. 横切る支えも無ければ変えない（見張り「部材のつながり」がつながっていない端として聞く）。

届かない端（ER-DRW-38・板 T-D2 の (4)）: 支えに届かず、越えた支えも無い端は、梁の線の先にある直交する支えのうち、
端から次の通り芯までの間（同じ通り芯の間）にある一番近い物の芯まで延ばす（`extend_short_ends`。読んだ端は残す）。
通り芯を越えた先の支えまでは延ばさない（区画をまたいで延ばすと、読めていない支えに載る梁を長くし過ぎる）。

片持ち梁（AI の答えの種類 CAN・頭が C／c・FC の梁の符号）は先が自由な端なので変えない。数量の式は変えない
（端の位置が変われば長さと接続が変わるだけ）。止めた本数と長さは読取の記録に残す（黙って変えない）。
"""

from __future__ import annotations

import re
from dataclasses import replace
from typing import Any

from src.services.slab_bays import Segment

# 端に支えがあるとみなす距離（実寸 m）。AI は梁の端を当たる梁の面で読むので、芯からは当たる梁の幅の半分ずれる。
# 基礎梁・大梁の幅は 1.2m 程度までなので、その半分。これより遠くまで越えた端だけを止める（図面ごとの値ではない）
BEAM_END_SUPPORT_REACH_M = 0.6

BEAM_TYPES = ("GIR", "BEM", "FGB")
SUPPORT_TYPES = ("GIR", "BEM", "FGB", "WAL", "RWL")
# 片持ち梁の符号（CG1・Cb1・cFb101・2CG1 など）。柱の符号 C1 は梁でないので対象にならない
# 基礎の片持ち梁は頭に F を付けて書く（FCG1）
CANTILEVER_SYMBOL = re.compile(r"^\d{0,2}F?[Cc][A-Za-z]{0,2}[GgBb]\d")


def _crosses(seg: Segment, other: Segment, reach: float) -> bool:
    """other（直交）が seg の線の上を通るか（other の区間が seg の芯の位置を含む）"""
    return other.direction != seg.direction and other.start - reach <= seg.across <= other.end + reach


def trim_dangling_ends(members: list[dict[str, Any]], columns: list[dict[str, Any]],
                       reach: float = BEAM_END_SUPPORT_REACH_M) -> list[dict[str, Any]]:
    """members の梁のうち、通り芯に付かなかった端が何にも載らず支えを越えている物を、最後に横切った支えで止める。

    members の梁は `_segment`（芯の線分）と `_free_ends`（(始点が通り芯に付かない, 終点が付かない)）を持つ。
    止めた梁は `_segment`・`_x`/`_y`・`length_m` を直し、`input_evidence["end_trimmed"]` に読んだ端と止めた所を残す。
    返り値は止めた端ごとの記録（読取の記録に入れる）。"""
    trimmed: list[dict[str, Any]] = []
    for member, seg, free, crossing in _free_beams(members, columns, reach):
        start, end = seg.start, seg.end
        records = []
        for side, free_end in (("start", free[0]), ("end", free[1])):
            if not free_end:
                continue
            at = start if side == "start" else end
            if any(abs(position - at) <= reach for position in crossing):
                continue    # 端に支えがある（読みどおり）
            inside = [p for p in crossing if start + reach < p < end - reach]
            if not inside:
                continue    # 横切る支えも無い（つながりの見張りが聞く）
            to = min(inside) if side == "start" else max(inside)
            records.append({"end": side, "read_m": round(at, 3), "to_m": round(to, 3)})
            if side == "start":
                start = to
            else:
                end = to
        if not records:
            continue
        _move_ends(member, seg, start, end)
        member["input_evidence"]["end_trimmed"] = {"rule": "ER-DRW-37", "ends": records}
        trimmed.extend({"symbol": member.get("name"), **record} for record in records)
    return trimmed


def extend_short_ends(members: list[dict[str, Any]], columns: list[dict[str, Any]], grid: dict[str, list[float]],
                      reach: float = BEAM_END_SUPPORT_REACH_M) -> list[dict[str, Any]]:
    """members の梁のうち、通り芯に付かなかった端が支えに届かない物を、同じ通り芯の間の次の支えの芯まで延ばす（ER-DRW-38）。

    grid は延びる向きごとの通り芯の実寸の位置（"X": X 方向の梁が延びる向きの通り芯〈x の位置〉、"Y": 同じく y）。
    延ばす先は、端から次の通り芯（その通り芯の上の支えを含む）までにある、梁の線を横切る支え（直交する梁・壁・柱）の
    一番近い物。その向きに通り芯が無い・間に支えが無い端は変えない（見張り「部材のつながり」が聞く）。
    trim_dangling_ends の後に呼ぶ（越えた端を先に止める）。延ばした梁は `input_evidence["end_extended"]` に
    読んだ端と延ばした先を残す。返り値は延ばした端ごとの記録（読取の記録に入れる）。"""
    extended: list[dict[str, Any]] = []
    for member, seg, free, crossing in _free_beams(members, columns, reach):
        lines = sorted(grid.get(seg.direction) or [])
        start, end = seg.start, seg.end
        records = []
        for side, free_end in (("start", free[0]), ("end", free[1])):
            if not free_end:
                continue
            at = start if side == "start" else end
            if any(abs(position - at) <= reach for position in crossing):
                continue    # 端に支えがある（読みどおり）
            if any(start + reach < p < end - reach for p in crossing):
                continue    # 越えた支えがある（trim_dangling_ends の受け持ち）
            if side == "start":
                bound = max((line for line in lines if line < at), default=None)
                ahead = [p for p in crossing if p < at and bound is not None and p >= bound - reach]
                to = max(ahead, default=None)
            else:
                bound = min((line for line in lines if line > at), default=None)
                ahead = [p for p in crossing if p > at and bound is not None and p <= bound + reach]
                to = min(ahead, default=None)
            if to is None:
                continue    # 同じ通り芯の間に支えが無い
            records.append({"end": side, "read_m": round(at, 3), "to_m": round(to, 3)})
            if side == "start":
                start = to
            else:
                end = to
        if not records:
            continue
        _move_ends(member, seg, start, end)
        member["input_evidence"]["end_extended"] = {"rule": "ER-DRW-38", "ends": records}
        extended.extend({"symbol": member.get("name"), **record} for record in records)
    return extended


def _free_beams(members: list[dict[str, Any]], columns: list[dict[str, Any]], reach: float):
    """通り芯に付かない端を持つ梁（片持ち梁を除く）ごとに、(部材, 芯の線分, 付かない端, 線を横切る支えの位置) を返す"""
    supports = [m for m in members if m.get("type") in SUPPORT_TYPES and "_segment" in m]
    points = [(float(c["_x"]), float(c["_y"])) for c in columns if "_x" in c and "_y" in c]
    for member in members:
        seg: Segment | None = member.get("_segment")
        free = member.get("_free_ends")
        if seg is None or not free or member.get("type") not in BEAM_TYPES:
            continue
        if member.get("_kind") == "CAN" or CANTILEVER_SYMBOL.match(str(member.get("name") or "")):
            continue
        others = [m["_segment"] for m in supports if m is not member]
        crossing = sorted({o.across for o in others if _crosses(seg, o, reach)} | {
            (px if seg.direction == "X" else py) for px, py in points
            if abs((py if seg.direction == "X" else px) - seg.across) <= reach})
        yield member, seg, free, crossing


def _move_ends(member: dict[str, Any], seg: Segment, start: float, end: float) -> None:
    member["_segment"] = replace(seg, start=start, end=end)
    middle = (start + end) / 2
    if seg.direction == "X":
        member["_x"] = middle
    else:
        member["_y"] = middle
    member["length_m"] = round(end - start, 2)
