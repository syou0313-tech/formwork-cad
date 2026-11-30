"""梁の端が何にも載っていない時、最後に横切った支えで止める（ER-DRW-37・決定 28 の続き・板 T-D2 の (3)）。

伏図の梁の端は、柱・壁・直交する梁（支え）のどれかに取り付く。符号の文字から両端を決められなかった梁
（小梁・寄りの基礎小梁など）は、AI が読んだ線の端をそのまま使うので、端が当たる梁を越えて隣の区画まで
延びることがある（読みの誤り）。ここでは、通り芯に付かなかった端だけを見て:

1. 端から BEAM_END_SUPPORT_REACH_M の内に支え（柱・壁・直交する梁）があれば、そのまま（読みどおり）。
2. 無く、梁の線が途中で直交する支えを横切っていれば、端に一番近い横切った支えの芯で止める（読んだ端は残す）。
3. 横切る支えも無ければ変えない（見張り「部材のつながり」がつながっていない端として聞く）。

片持ち梁（AI の答えの種類 CAN・頭が C／c の梁の符号）は先が自由な端なので変えない。数量の式は変えない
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
CANTILEVER_SYMBOL = re.compile(r"^\d{0,2}[Cc][A-Za-z]{0,2}[GgBb]\d")


def _crosses(seg: Segment, other: Segment, reach: float) -> bool:
    """other（直交）が seg の線の上を通るか（other の区間が seg の芯の位置を含む）"""
    return other.direction != seg.direction and other.start - reach <= seg.across <= other.end + reach


def trim_dangling_ends(members: list[dict[str, Any]], columns: list[dict[str, Any]],
                       reach: float = BEAM_END_SUPPORT_REACH_M) -> list[dict[str, Any]]:
    """members の梁のうち、通り芯に付かなかった端が何にも載らず支えを越えている物を、最後に横切った支えで止める。

    members の梁は `_segment`（芯の線分）と `_free_ends`（(始点が通り芯に付かない, 終点が付かない)）を持つ。
    止めた梁は `_segment`・`_x`/`_y`・`length_m` を直し、`input_evidence["end_trimmed"]` に読んだ端と止めた所を残す。
    返り値は止めた端ごとの記録（読取の記録に入れる）。"""
    supports = [m for m in members if m.get("type") in SUPPORT_TYPES and "_segment" in m]
    points = [(float(c["_x"]), float(c["_y"])) for c in columns if "_x" in c and "_y" in c]
    trimmed: list[dict[str, Any]] = []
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
        member["_segment"] = replace(seg, start=start, end=end)
        middle = (start + end) / 2
        if seg.direction == "X":
            member["_x"] = middle
        else:
            member["_y"] = middle
        member["length_m"] = round(end - start, 2)
        member["input_evidence"]["end_trimmed"] = {"rule": "ER-DRW-37", "ends": records}
        trimmed.extend({"symbol": member.get("name"), **record} for record in records)
    return trimmed
