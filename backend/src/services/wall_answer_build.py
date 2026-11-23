"""壁の質問の答えから、1 枚の壁＋開口の作る値を出す（残作業 04 の 2 段目・2026-11-18）。

決め（`docs/plans/2026-11-18-wall03-decisions.md` §1）:
- 区間ごとに **1 枚の壁**（柱の面から柱の面・床板等の天端から梁等の下端の内法ちょうど）＋**開口**で作る。
  腰壁・垂壁は開口の上下に残る部分として表す。壁が上位の部材と重なると、0.5㎡ を超える開口と併存した時に
  体積が計算の誤りになる（`estimation_service.py` の守り）ので、重なりは 0 にする。
- 内法が 1 つの箱にならない区間（端に柱の面が無い・区間の途中に柱がある・上や下の部材の面の高さが区間の中で変わる・
  既にある壁と重なる）は作らず、理由を付けて聞く。既にある壁が答えの壁の形を覆う区間は作らず「既にある壁で数えた」
  （status "covered"）とする（段A の A-4・2026-11-19）。
- 上下の面の切れ端のうち、端の柱の際の何も無い空きで、その柱の壁の向きの大きさより短い物は、面が柱の面まで続く
  とみなして作り、``bridged`` に ``end_gap`` を付けて残す（2026-11-22・優先表 C5。梁・床板が柱の面の手前で止まって
  読まれた所。計画 §10・§20）。区間の途中の空き・別の高さの部材が入る空き・柱の無い端の空きは今までどおり聞く。
- 下の天端が区間の中で段になる時（床板の天端 FL と FL−10 など）は、段の上の部材が一番低い天端まで届いて壁の下に
  空きが残らなければ、一番低い天端から 1 枚で立て、``bottom_steps`` に残す（2026-11-23 第 89 回・計画 §28）。段の上の
  部材は壁より先の部分なので重なりは壁から引かれ（形の計算 B・独立の手計算）、側面は段どおりに測られる。重なりは
  壁の下端にあり、腰壁の上の開口と交わらない（交わる時の体積の守りは `estimation_service._overlap_inside_openings`）。
- 端の柱が壁の下端まで届くかは、柱の下端から、柱の平面に重なり上下につながる下の部材（柱と梁の仕口）の下端までを
  柱のコンクリートとみなして測る（``_joint_bottom``・2026-11-23 第 80 回）。直交する梁の天端が FL で柱がそこに立ち、
  壁の下の梁・床板が FL−10・FL−100 の時、壁の端の面は仕口のコンクリートに当たる。閉じた所は ``joint_closed`` に残す。

答えの高さの測り方（質問の文と同じ。この関数の決め）:
- 腰壁の高さは、既定でその階の床の高さ（FL・``floor_level``）から上へ（``koshi_from="floor"``）。軸組図の寸法の
  連なりは FL の線から測る（岐阜の軸組図 43 頁: 1 階の 1,150 は 1FL から・壁の下の基礎梁の天端 1FL−400 からではない。
  2 階の 650 は 2FL から・梁の天端 FL−10 からではない。計画 §18）。床の天端が下がる所で、図面が下がった天端から
  寸法を書く時（岐阜の 4 階 YA2「4FL−190 の床から 750」）は ``koshi_from="bottom"``（壁の下端＝下の部材の天端から）を選ぶ。
- 垂壁の高さは、壁の上端（上の部材の下端）から下へ（軸組図の「梁の下に 490」の書き方）。
- 全高は開口を作らない。開口を読んでいないので ``openings_read`` は False（帳票の未確定の文に出す側の材料）。

この関数は DB に触れない。座標はすべて同じ座標系の m（呼ぶ側が部材の箱と通りを揃えて渡す）。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Any, Iterable, Literal

from shapely.geometry import box as _rect
from shapely.ops import unary_union

from src.services.calculation_constants import CONTACT_REACH_M, SMALL_OPENING_THRESHOLD

TOL = 0.001          # 同じ面の高さ・接するとみなす差（m）。これより小さい重なり・すき間は面の一致として扱う
# 建物で意図して空けるすき間（構造スリット・エキスパンションジョイント）の最小（m）。`calculation_constants` の
# CONTACT_GAP_M の説明と同じ知識。壁の下・上の面で、区間の途中のこれより短い何も無い継ぎ目は読取の位置の差として
# つなぐ（``_face_level``・2026-11-23）。部材の接続の決まり（CONTACT_REACH_M）には使わない
INTENDED_GAP_MIN_M = 0.02
ROUND = 4            # 作る値の丸め（m・0.1mm。部材の位置の丸めと同じ）

Kind = Literal["full", "koshi", "tare", "koshi_tare"]
KINDS = ("full", "koshi", "tare", "koshi_tare")
KoshiFrom = Literal["floor", "bottom"]
KOSHI_FROM = ("floor", "bottom")


@dataclass(frozen=True)
class Box:
    """軸に平行な箱（m）"""
    x0: float
    x1: float
    y0: float
    y1: float
    z0: float
    z1: float


@dataclass(frozen=True)
class WallSection:
    """壁を作る区間。axis="x" は X の向きに走る壁（y=line）、"y" は Y の向きに走る壁（x=line）。
    line は壁の厚さの中心の位置、start・end は区間の両端の通りの位置（端の柱の中に入っている位置）。
    band_from・band_to は区間の中で帯が覆う範囲（壁の向きの位置・小さい側から）、band_gap は帯の間の一番広い途切れ（m）。
    袖壁（片端に柱の面が無い区間）の端を決める材料（段A の 6）。持たない区間（None）は袖壁として作らない"""
    axis: Literal["x", "y"]
    line: float
    start: float
    end: float
    thickness: float
    band_from: float | None = None
    band_to: float | None = None
    band_gap: float | None = None


@dataclass(frozen=True)
class WallAnswer:
    kind: Kind
    koshi: float | None = None    # 腰壁の高さ（m・koshi_from から）
    tare: float | None = None     # 垂壁の高さ（m・上端から）
    koshi_from: KoshiFrom = "floor"   # 腰壁の高さの基準: "floor"＝その階の FL・"bottom"＝壁の下端（下の部材の天端）
    # 一部だけの壁（2026-11-23 第 82 回）: 壁の長さ（m）・その端からの空き（m）・どちらの端から（区間の start・end。
    # None は柱の面のある端が 1 つだけならその端）。長さが None なら区間いっぱい（柱の面の間）
    length: float | None = None
    offset: float = 0.0
    from_end: Literal["start", "end"] | None = None


def _ask(code: str, reason: str, **detail: Any) -> dict[str, Any]:
    return {"status": "ask", "code": code, "reason": reason, **detail}


def _along(b: Box, axis: str) -> tuple[float, float]:
    return (b.x0, b.x1) if axis == "x" else (b.y0, b.y1)


def _across(b: Box, axis: str) -> tuple[float, float]:
    return (b.y0, b.y1) if axis == "x" else (b.x0, b.x1)


def _overlap(lo1: float, hi1: float, lo2: float, hi2: float) -> float:
    return min(hi1, hi2) - max(lo1, lo2)


def _plan(axis: str, along: tuple[float, float], across: tuple[float, float]):
    """平面の矩形（shapely）。x・y の順に直す"""
    if axis == "x":
        return _rect(along[0], across[0], along[1], across[1])
    return _rect(across[0], along[0], across[1], along[1])


def _face_level(boxes: list[Box], footprint, upper: bool, axis: str = "x",
                ends: tuple[float, float] | None = None
                ) -> tuple[float | None, str | None, list[dict[str, float]], list[dict[str, Any]]]:
    """壁の平面の矩形の真上（upper）または真下の部材の面の高さ。面が矩形全体を 1 つの高さで覆わなければ None と理由。
    3 つ目は、覆わない時の面の高さごとの覆う割合（近い順・高さで分けて聞く時の材料。覆わない残りは z=None）。
    4 つ目は、一番近い面が覆わない所の切れ端ごとの位置と大きさ（``_gaps``）。

    接する幅（``CONTACT_REACH_M``・2.25mm）より細い切れ端は、面が続いているとみなす（部材の接続の決まりと同じ・
    AI が読んだ位置の誤差で本当は接している部材の間にできる 0.5〜2mm のすき間。意図して空けるすき間は 20mm 以上）。
    細い切れ端だけの時は面の高さを返し、4 つ目にその切れ端を残す（黙ってつながない）。

    ends（始めの端・終わりの端で、端の柱の壁の向きの大きさ。柱の無い端は 0）を渡すと、端の柱の際の切れ端
    （矩形の片方の端だけに届く）で、その端の柱の大きさより短く、どの部材も入っていない（何も無い空き）物も
    続いているとみなし、切れ端に ``end_gap``（"start"／"end"）を付ける（2026-11-22・梁や床板が柱の面の手前で止まって
    読まれた所。梁は柱に取り付くので柱の面まで続く。閾値を新しく決めず、同じ区間の柱の大きさで測る）。

    区間の途中（どちらの端にも届かない）の切れ端で、壁の向きの長さが意図して空けるすき間（``INTENDED_GAP_MIN_M``・20mm）
    より短く、どの部材も入っていない物も続いているとみなし、``seam``: True を付ける（2026-11-23・同じ高さの 2 本の梁・
    床板が数 mm 離れて読まれた継ぎ目。岐阜の読み直しで 2.6〜4.3mm）"""
    hits = [b for b in boxes if _plan_of(b).intersection(footprint).area > TOL * TOL]
    if not hits:
        return None, "none", [], []
    level = min(b.z0 for b in hits) if upper else max(b.z1 for b in hits)
    same = [b for b in hits if abs((b.z0 if upper else b.z1) - level) <= TOL]
    pieces = _gaps(footprint.difference(unary_union([_plan_of(b) for b in same])), footprint, axis, with_parts=True)
    gaps, opened = _bridge(pieces, hits, _along_length(footprint, axis), ends)
    if opened:
        return None, "uneven", _levels(hits, footprint, upper), gaps
    return level, None, [], gaps


def _bridge(pieces: list[Any], hits: list[Box], length: float,
            ends: tuple[float, float] | None) -> tuple[list[dict[str, Any]], bool]:
    """切れ端（``_gaps`` の with_parts）のうち、細い物・端の柱の際の何も無い空き（``end_gap``）・区間の途中の何も無い
    継ぎ目（``seam``）をつなぐ（決めは ``_face_level``）。戻り値は切れ端の一覧と、つながない切れ端が残るか"""
    gaps = [g for g, _part in pieces]
    for gap, part in pieces:
        if gap["thin"] or any(_plan_of(b).intersection(part).area > TOL * TOL for b in hits):
            continue                                   # 細い（もうつなぐ）・何かの部材が入っている（段差）
        side = _end_side(gap, length)
        if side is not None:
            if ends is not None and gap["length"] < ends[0 if side == "start" else 1]:
                gap["end_gap"] = side
        elif _mid(gap, length) and gap["length"] < INTENDED_GAP_MIN_M - TOL * TOL:
            gap["seam"] = True
    return gaps, any(not g["thin"] and "end_gap" not in g and "seam" not in g for g in gaps)


def _stepped_bottom(boxes: list[Box], footprint, axis: str,
                    ends: tuple[float, float] | None) -> tuple[float, list[dict[str, Any]]] | None:
    """下の天端が区間の中で段になる時に、一番低い天端から壁を立てられるか（2026-11-23 第 89 回・計画 §28）。

    段の上の部材（床板・梁・基礎梁・基礎）は、躯体の区分の順序で壁より先の部分なので、壁の箱が一番低い天端まで
    下りて段の上の部材に重なっても、重なりは壁から引かれる（形の計算 B と独立の手計算は、壁の側面を段どおりに測る）。
    立てられるのは、壁の平面の矩形の真下を、一番低い天端まで届く部材（下端が一番低い天端以下）が覆う時だけ
    （覆わない所が残ると、壁が何も無い所へ下りる）。切れ端のつなぎは ``_face_level`` と同じ（``_bridge``）。
    戻り値: (一番低い天端, 切れ端) か None"""
    hits = [b for b in boxes if _plan_of(b).intersection(footprint).area > TOL * TOL]
    # 一番低い天端は、上から見える面（``_levels``）の中で一番低い高さ。ほかの部材の真下に隠れた部材の天端
    # （基礎梁の下の基礎など）までは下りない
    seen = [level["z"] for level in _levels(hits, footprint, upper=False) if level["z"] is not None]
    if not seen:
        return None
    low = min(seen)
    filled = [b for b in hits if b.z0 <= low + TOL]
    pieces = _gaps(footprint.difference(unary_union([_plan_of(b) for b in filled])), footprint, axis, with_parts=True)
    gaps, opened = _bridge(pieces, hits, _along_length(footprint, axis), ends)
    return None if opened else (low, gaps)


def _mid(gap: dict[str, Any], length: float) -> bool:
    """切れ端が矩形のどちらの端にも届かない（区間の途中の継ぎ目）か"""
    return gap["from"] > TOL and gap["from"] + gap["length"] < length - TOL


def _along_length(footprint, axis: str) -> float:
    x0, y0, x1, y1 = footprint.bounds
    return (x1 - x0) if axis == "x" else (y1 - y0)


def _end_side(gap: dict[str, Any], length: float) -> str | None:
    """切れ端が矩形の片方の端だけに届けば、その端（"start"／"end"）。両端に届く・どちらにも届かない時は None"""
    at_start = gap["from"] <= TOL
    at_end = gap["from"] + gap["length"] >= length - TOL
    if at_start == at_end:
        return None
    return "start" if at_start else "end"


def _column_size(columns: list[Box], axis: str) -> float:
    """端の柱の壁の向きの大きさ（m・端に柱が無ければ 0）"""
    # 切れ端の長さと同じ丸め（0.1mm）で比べる（0.6 角の柱が 0.6000000000000005 になって 600mm の空きをつながない）
    return round(max((_along(c, axis)[1] - _along(c, axis)[0] for c in columns), default=0.0), ROUND)


def _gaps(rest, footprint, axis: str, with_parts: bool = False) -> list[Any]:
    """一番近い面が覆わない所の切れ端（面積が TOL² を超える物）ごとに、区間の始めの柱の面からの位置（from）・
    壁の向きの長さ（length）・厚さの向きの幅（width）（m・0.1mm）と、接する幅より細いか（thin）。位置の順。
    細い＝切れ端の縁を内側へ接する幅の半分ずつ、角を立てたまま（mitre）削ると何も残らない。部材の箱は軸に平行なので、
    切れ端に入る軸に平行な正方形の一辺が接する幅以下ということ（L 字につながった 2mm の切れ端も細い・
    4mm の継ぎ目は細くない）"""
    parts = getattr(rest, "geoms", [rest])
    fx0, fy0, _, _ = footprint.bounds
    out = []
    for part in parts:
        if part.is_empty or part.area <= TOL * TOL:
            continue
        x0, y0, x1, y1 = part.bounds
        a0, a1, c0, c1 = (x0, x1, y0, y1) if axis == "x" else (y0, y1, x0, x1)
        out.append(({"from": round(a0 - (fx0 if axis == "x" else fy0), ROUND), "length": round(a1 - a0, ROUND),
                     "width": round(c1 - c0, ROUND), "thin": part.buffer(-CONTACT_REACH_M / 2, join_style=2).is_empty},
                    part))
    out.sort(key=lambda item: item[0]["from"])
    return out if with_parts else [g for g, _part in out]


def _levels(hits: list[Box], footprint, upper: bool) -> list[dict[str, float]]:
    """面の高さごとに、壁の平面の矩形のうち、その高さが一番近い面になる割合"""
    remaining, out = footprint, []
    faces = sorted({round(b.z0 if upper else b.z1, ROUND) for b in hits}, reverse=not upper)
    for z in faces:
        same = [b for b in hits if abs((b.z0 if upper else b.z1) - z) <= TOL]
        part = unary_union([_plan_of(b) for b in same]).intersection(remaining)
        if part.area > TOL * TOL:
            out.append({"z": z, "share": round(part.area / footprint.area, 3)})
            remaining = remaining.difference(part)
    if remaining.area > TOL * TOL:
        out.append({"z": None, "share": round(remaining.area / footprint.area, 3)})
    return out


def _plan_of(b: Box):
    return _rect(b.x0, b.y0, b.x1, b.y1)


def _thin(part) -> bool:
    """切れ端の全部が接する幅（``CONTACT_REACH_M``）より細いか（``_gaps`` の thin と同じ決め）"""
    return part.is_empty or part.buffer(-CONTACT_REACH_M / 2, join_style=2).is_empty


def _existing_cover(walls: list[Box], footprint, axis: str, along: tuple[float, float], height: tuple[float, float],
                    opening: dict[str, float] | None) -> dict[str, Any] | None:
    """既にある壁が、作る壁の内法の中で答えの壁の形をどれだけ覆うか（段A の A-4・2026-11-19）。重なる壁が無ければ None。

    壁の立面（壁の向きの位置×高さ）で測る。答えの形＝内法の矩形から開口を引いた所。既にある壁は、平面で壁の矩形と
    重なり高さも重なる物を、内法の矩形で切って立面へ写す（厚さの向きの重なり方は見ない。中心がずれて読まれた壁も同じ壁）。
    覆う（covered）＝答えの形の覆わない所（missing）と、答えの形の外の内法へはみ出す所（extra・開口の所の壁など）の
    どちらも、接する幅より細い切れ端しか無い（閾値を新しく決めない。面の続きを見る ``_face_level`` と同じ決め）。
    面積は片面の m²（0.01 で丸め）"""
    a0, a1 = along
    z0, z1 = height
    hits = [w for w in walls if _plan_of(w).intersection(footprint).area > TOL * TOL and _overlap(w.z0, w.z1, z0, z1) > TOL]
    if not hits:
        return None
    inner = _rect(a0, z0, a1, z1)
    target = inner
    if opening is not None:
        bottom = z0 + opening["offset_z"]
        target = inner.difference(_rect(a0, bottom, a1, bottom + opening["height"]))
    elevations = [_rect(_along(w, axis)[0], w.z0, _along(w, axis)[1], w.z1) for w in hits]
    existing = unary_union(elevations).intersection(inner)
    missing = target.difference(existing)
    extra = existing.difference(target)
    return {"covered": _thin(missing) and _thin(extra), "walls": len(hits),
            "target_m2": round(target.area, 2), "covered_m2": round(target.intersection(existing).area, 2),
            "missing_m2": round(missing.area, 2), "extra_m2": round(extra.area, 2)}


def _valid_height(value: float | None) -> bool:
    return value is not None and math.isfinite(value) and value > TOL


def end_column_spans(columns: Iterable[Box], section: WallSection, *, grid_line: float) -> list[tuple[float, float]]:
    """区間の端の柱のうち、通り芯をまたぐ物（その通りの柱）の厚さの向きの範囲（``thicken_to_wall_face`` の framing）"""
    axis = section.axis
    lo, hi = sorted((section.start, section.end))
    out: list[tuple[float, float]] = []
    for c in columns:
        c_lo, c_hi = _across(c, axis)
        a_lo, a_hi = _along(c, axis)
        if c_lo - TOL <= grid_line <= c_hi + TOL and (a_lo - TOL <= lo <= a_hi + TOL or a_lo - TOL <= hi <= a_hi + TOL):
            out.append((c_lo, c_hi))
    return out


def thicken_to_wall_face(boxes: Iterable[Box], section: WallSection, *, grid_line: float,
                         face: float, along_only: bool = False,
                         framing: Iterable[tuple[float, float]] = ()) -> tuple[list[Box], int]:
    """注記「外周部の柱梁は、腰壁面まで増打ち」「腰壁面は、柱芯より 730」の増打ちを、端の柱の面・上下の面を探すためだけに
    箱へ足す（描き方の知識 32・2026-11-18）。戻り値は (箱の列, 延ばした数)。

    - grid_line は壁の区間の通り芯の位置（厚さの向き）、face は注記の柱芯から腰壁面までの距離（m）。
    - 延ばすのは、通り芯をまたぐ箱（その通りの柱・梁）だけ。厚さの向きに、壁の側へ壁の外の面まで延ばす。
      呼ぶ側は柱と梁だけを渡す（注記は柱梁。床板は延ばさない）。梁は ``along_only=True`` で、壁と同じ向きに走る物
      （外周の梁）だけにする。壁に直交して通り芯で止まる梁を延ばすと、その梁の天端・下端が壁の上下の面に混ざる。
    - 壁が注記の距離の中にある時だけ（壁の中心が通り芯から face 以内・壁が通り芯の片側にある）。
      壁の外の面は注記の腰壁面に当たる。帯の位置の読みの誤差は、壁の厚さの半分まで（帯を腰壁面の帯と見分ける窓と同じ）。
    - framing（区間の端のその通りの柱の厚さの向きの範囲・``end_column_spans``）を渡すと、梁（``along_only``）は通り芯を
      またがなくても、その柱の範囲に平面で重なれば、その通りの梁として延ばす（2026-11-23 第 86 回・計画
      `2026-11-18-wall03-decisions.md` §26）。両端が柱に付く外周の梁は芯が通り芯の上に描かれるが、読んだ芯が通り芯から
      内側へ寄って取り込まれることがある（描き方の知識 33・反省の台帳 27・見張り「梁の芯と通り芯」が聞く）。梁の天端・下端の
      高さは寄っても正しいので、壁の上下の面を探すのに使う。閾値は新しく決めず、その通りの柱の大きさで測る。延ばした箱は
      読んだ梁の面から壁の外の面まで（梁の位置そのものは直さない）。
    - 増打ちそのものの数量（柱・梁の型枠の面が外へ動く・体積が増える）はここでは変えない。返す箱は探すためだけに使う。
    """
    boxes = list(boxes)
    spans = list(framing) if along_only else []
    t = section.thickness
    offset = section.line - grid_line
    if not (math.isfinite(face) and face > TOL and math.isfinite(t) and t > TOL):
        return boxes, 0
    if abs(offset) - t / 2 < -TOL or abs(offset) > face + TOL:
        return boxes, 0                    # 壁が通り芯をまたぐ、または注記の距離の外
    # 壁の平面の矩形（build_wall_from_answer の across）と同じ式で求める。丸めると 0.05mm の細い帯が覆われずに残る
    w0, w1 = section.line - t / 2, section.line + t / 2
    out: list[Box] = []
    changed = 0
    for b in boxes:
        lo, hi = _across(b, section.axis)
        a_lo, a_hi = _along(b, section.axis)
        on_line = lo - TOL <= grid_line <= hi + TOL or any(_overlap(lo, hi, s0, s1) > TOL for s0, s1 in spans)
        if not on_line or (along_only and a_hi - a_lo <= hi - lo):
            out.append(b)
            continue
        if (w1 <= hi + TOL) if offset > 0 else (w0 >= lo - TOL):
            out.append(b)              # 既に腰壁面まである
            continue
        new_lo, new_hi = (lo, w1) if offset > 0 else (w0, hi)
        changed += 1
        if section.axis == "x":
            out.append(Box(b.x0, b.x1, new_lo, new_hi, b.z0, b.z1))
        else:
            out.append(Box(new_lo, new_hi, b.y0, b.y1, b.z0, b.z1))
    return out, changed


def stand_columns_on_feet(columns: Iterable[Box], below: Iterable[Box], *,
                          story_floor: float | None) -> tuple[list[Box], int]:
    """柱の下端を、同じ階の中の足元の部材の天端まで下げた箱を返す（端の柱の面を探すためだけ・2026-11-18）。
    戻り値は (箱の列, 下げた数)。

    足元の決めは最下階の柱の決め（`lowest_column.py` の 4・5、`docs/formwork_calculation_explanation.md` 2.4 の 4）と同じ:
    平面が柱と重なり、天端が柱の下端と同じか下で、柱のある下の階の高さ（story_floor）より上の床板・梁。天端が FL−10
    （床板の天端の凡例）のように柱の下端から少し離れていても足元とみなす。柱のコンクリートは足元の天端まで続くので、
    壁の端の面は足元の天端から柱に当たる。足元が幾つもあれば一番高い天端まで（間に別の部材を挟まない）。

    - story_floor は柱のある階の 1 つ下の階の高さ（m・絶対座標）。None（一番低い階）は下げない（最下階の柱は、計算の
      根拠に記録された最下階の柱の決めで呼ぶ側が延ばす。決めで延ばさなかった柱はここで黙って延ばさない）。
    - 1 階分下の部材（天端が story_floor 以下）は足元にしない（壁の下端が 1 階分下に見つかった区間を作らない）。
    - 柱の数量（型枠の面・体積）は変えない。返す箱は探すためだけに使う。
    """
    columns, below = list(columns), list(below)
    if story_floor is None or not math.isfinite(story_floor):
        return columns, 0
    out: list[Box] = []
    changed = 0
    for c in columns:
        plan = _plan_of(c)
        feet = [b.z1 for b in below
                if story_floor + CONTACT_REACH_M < b.z1 <= c.z0 + CONTACT_REACH_M
                and plan.intersection(_plan_of(b)).area > TOL * TOL]
        top = max(feet, default=None)
        if top is not None and top < c.z0 - TOL:
            out.append(Box(c.x0, c.x1, c.y0, c.y1, top, c.z1))
            changed += 1
        else:
            out.append(c)
    return out, changed


def _joint_bottom(column: Box, below: list[Box]) -> float:
    """柱のコンクリートが下へ続く一番低い高さ（m）。柱の下端から、柱の平面に重なり、天端が今の下端から接する幅
    （``CONTACT_REACH_M``）の中にある下の部材（柱と梁の仕口の梁・床板）の下端まで、つながる限り下げる。柱の下端より
    上に天端がある部材（柱の中に入る物）は使わない。つながる部材が無ければ柱の下端のまま。柱の箱・数量は変えない
    （壁の端の面が空くかを見るためだけ）"""
    plan = _plan_of(column)
    joined = [b for b in below if b.z1 <= column.z0 + CONTACT_REACH_M
              and plan.intersection(_plan_of(b)).area > TOL * TOL]
    bottom = column.z0
    moved = True
    while moved:
        moved = False
        for b in joined:
            if b.z0 < bottom - TOL and b.z1 >= bottom - CONTACT_REACH_M:
                bottom, moved = b.z0, True
    return bottom


def story_bounds(elevation: float, floor_elevations: Iterable[float]) -> tuple[float | None, float | None]:
    """``members_in_story`` に渡す、壁のある階（elevation）の下の境（1 つ下の階の高さ）と上の境（次の階の高さ）。

    1 つ下の階が一番低い階（基礎の階など）の時は、下の境を None にする（基礎梁・独立基礎の天端は基礎の階の高さに
    あり、1 階の壁はその上に立つ。基礎を別の階にした案件と 1 階に置いた案件で、1 階の壁の数え方を変えない）。
    一番低い階の壁も None。次の階が無ければ上の境も None。"""
    levels = sorted({float(e) for e in floor_elevations if math.isfinite(float(e))})
    lower = [e for e in levels if e < elevation - TOL]
    upper = [e for e in levels if e > elevation + TOL]
    return (lower[-1] if len(lower) >= 2 else None), (upper[0] if upper else None)


def members_in_story(below: Iterable[Box], above: Iterable[Box], *, story_floor: float | None,
                     next_floor: float | None) -> tuple[list[Box], list[Box], dict[str, int]]:
    """壁の下・上を探す部材を、壁のある階の中に面がある物に絞る（2026-11-18・計画 §11）。戻り値は (下, 上, 外した数)。

    その階に壁の下・上の部材が無い時に、1 階分離れた床板・梁の面を拾って、柱の高さを超える壁や 1 階分高い壁を作らない
    （「下が無い」「上が無い」として聞く）。境は柱の足元の決め（``stand_columns_on_feet``・最下階の柱の決めの 4・5）と同じ:
    - 下: 天端が 1 つ下の階の高さ（story_floor）＋接する幅より上の物。天端が下の階の高さにある物は下の階の床。
    - 上: 下端が次の階の高さ（next_floor）−接する幅より下の物。下端が次の階の高さにある物は次の階の上に載る部材。
    - None は絞らない（境は ``story_bounds``。一番低い階と基礎の階の直上の階の下・一番高い階の上。基礎・屋根の部材を外さない）。
    外した数は呼ぶ側が記録に残す（黙って捨てない）。部材の数量は変えない。
    """
    below, above = list(below), list(above)
    keep_below = below if story_floor is None or not math.isfinite(story_floor) else \
        [b for b in below if b.z1 > story_floor + CONTACT_REACH_M]
    keep_above = above if next_floor is None or not math.isfinite(next_floor) else \
        [b for b in above if b.z0 < next_floor - CONTACT_REACH_M]
    return keep_below, keep_above, {"below": len(below) - len(keep_below), "above": len(above) - len(keep_above)}


def _free_end(section: WallSection, lo: float, hi: float, start_cols: list[Box], end_cols: list[Box],
              crossing: list[Box], walls: list[Box], across: tuple[float, float]) -> dict[str, Any] | None:
    """袖壁（段A の 6・2026-11-19）: 片端だけに柱の面がある区間で、柱の無い端を帯の端で止められるか。
    帯の範囲を持たない区間は None（今までどおり聞く）。止められる時は {"free_end": {"end", "at", "from_grid"}}
    （at は壁の端の位置・from_grid は柱の無い端の通りから帯の端までの長さ）。柱の面と帯の端の間に長さが残らない時は
    {"clear": False, "free_end": ...}。止められない時は {"why": 理由, ...}（呼ぶ側が「柱の面が無い」で聞く）:
    - ``band_gap``: 帯が接する幅（``CONTACT_REACH_M``）より広く途切れる（どこまでが 1 枚の壁か分からない）。
    - ``band_reaches_column_place``: 帯の端が、柱の無い端の通りから、反対の端の柱の面と同じ長さ以下の所まで来る
      （柱があれば面になる所まで壁が届く＝柱の読み落としの疑い。閾値を新しく決めず、同じ区間の柱の大きさで測る）。
    - ``touches_member``: 帯の端に、壁の厚さの帯を横切る別の柱・壁が接する（端の面が空いていない）。
    帯の端の小口は、作った壁の端の面として計算が型枠に数える（柱の側の端は柱が先なので数えない）"""
    if section.band_from is None or section.band_to is None:
        return None
    b0, b1 = sorted((float(section.band_from), float(section.band_to)))
    if not (math.isfinite(b0) and math.isfinite(b1)):
        return None
    axis = section.axis
    free_side = "end" if start_cols else "start"
    if free_side == "end":
        at, from_grid = b1, hi - b1
        reach = max(_along(c, axis)[1] for c in start_cols) - lo
    else:
        at, from_grid = b0, b0 - lo
        reach = hi - min(_along(c, axis)[0] for c in end_cols)
    out: dict[str, Any] = {"end": free_side, "at": round(at, ROUND), "from_grid": round(from_grid, ROUND)}
    gap = section.band_gap
    if gap is not None and (not math.isfinite(gap) or gap > CONTACT_REACH_M):
        return {**out, "why": "band_gap", "gap": round(gap, ROUND) if math.isfinite(gap) else None}
    if from_grid < reach + TOL:
        return {**out, "why": "band_reaches_column_place", "column_reach": round(reach, ROUND)}
    face = max(_along(c, axis)[1] for c in start_cols) if free_side == "end" else \
        min(_along(c, axis)[0] for c in end_cols)
    if (at - face if free_side == "end" else face - at) <= TOL:
        return {"clear": False, "free_end": out}
    known = set(map(id, start_cols + end_cols))
    others = [c for c in crossing if id(c) not in known] + [w for w in walls if _overlap(*_across(w, axis), *across) > TOL]
    # 壁の長さの中に入り込む物は除く（柱は「区間の途中に柱」、壁は既にある壁の覆いで、あとで測る）
    span = (min(face, at), max(face, at))
    touching = [b for b in others if _along(b, axis)[0] - CONTACT_REACH_M <= at <= _along(b, axis)[1] + CONTACT_REACH_M
                and _overlap(*_along(b, axis), *span) <= TOL]
    if touching:
        return {**out, "why": "touches_member", "count": len(touching)}
    return {"free_end": out}


def _answer_span(section: WallSection, answer: WallAnswer, lo: float, hi: float,
                 face_lo: float | None, face_hi: float | None) -> dict[str, Any] | None:
    """一部だけの壁の答え（長さ・空き・どちらの端から）から、壁の向きの範囲を決める（2026-11-23 第 82 回）。

    face_lo・face_hi: 区間の小さい側・大きい側の端の面（柱など。無ければ None）。長さと空きは、答えの端の面から
    （面が無い端は通り芯から）区間の内へ測る。範囲は両端の面（無い端は通り芯）の間に収まらなければ聞く。
    長さの答えが無ければ None。作れる時 ``{"a0", "a1", "free_lo", "free_hi", "mark"}``（free は端の面に届かない＝
    空いた端。小口は計算が壁の端の面として数える）。作れない時は聞く形（``status: ask``）"""
    if answer.length is None:
        return None
    offset = answer.offset
    if not _valid_height(answer.length) or not (isinstance(offset, (int, float)) and math.isfinite(offset)
                                                and offset >= 0):
        return _ask("bad_range", "一部だけの壁の長さ・端からの空きが正しい数でない")
    start_is_lo = section.start <= section.end
    sides = {"start": face_lo if start_is_lo else face_hi, "end": face_hi if start_is_lo else face_lo}
    side = answer.from_end
    if side is None:
        with_face = [name for name, face in sides.items() if face is not None]
        if len(with_face) != 1:
            return _ask("range_side", "一部だけの壁が、区間のどちらの端から始まるかを聞く（柱の面が両端にある・どちらにも無い）")
        side = with_face[0]
    if side not in sides:
        return _ask("range_side", "一部だけの壁が、区間のどちらの端から始まるかを聞く")
    limit_lo = face_lo if face_lo is not None else lo
    limit_hi = face_hi if face_hi is not None else hi
    length = float(answer.length)  # type: ignore[arg-type]
    if (side == "start") == start_is_lo:
        a0 = limit_lo + offset
        a1 = a0 + length
    else:
        a1 = limit_hi - offset
        a0 = a1 - length
    if a0 < limit_lo - TOL or a1 > limit_hi + TOL:
        return _ask("range_outside", "答えた一部だけの壁が、区間の端（柱の面・柱が無ければ通り芯）の間に収まらない",
                    clear_length=round(limit_hi - limit_lo, ROUND))
    a0, a1 = max(a0, limit_lo), min(a1, limit_hi)
    free_lo = face_lo is None or a0 - face_lo > TOL
    free_hi = face_hi is None or face_hi - a1 > TOL
    free = {"start": free_lo if start_is_lo else free_hi, "end": free_hi if start_is_lo else free_lo}
    return {"a0": a0, "a1": a1, "free_lo": free_lo, "free_hi": free_hi,
            "mark": {"from": side, "offset": round(offset, ROUND), "length": round(length, ROUND),
                     "free": [name for name in ("start", "end") if free[name]]}}


def build_wall_from_answer(section: WallSection, answer: WallAnswer, *, columns: Iterable[Box],
                           below: Iterable[Box], above: Iterable[Box],
                           walls: Iterable[Box] = (), floor_level: float | None = None,
                           opening_threshold: float = SMALL_OPENING_THRESHOLD) -> dict[str, Any]:
    """答えから 1 枚の壁＋開口の作る値を返す（``_build_full``）。垂壁の答えで、床から梁の下までの 1 枚が作れない時
    （``TARE_ONLY_CODES``）は、垂壁の部分だけの壁を試す（``_build_tare_only``・2026-11-22）。それも作れない時は、
    もとの聞く理由に ``tare_only``（垂壁だけで作れなかった理由）を添えて返す（聞く符号と文は変えない）。
    腰壁の答えで、上の梁・床板の下端が区間の中で変わる時（``KOSHI_ONLY_CODES``）は、腰壁の部分だけの壁（下の天端から
    腰壁の上端まで・開口なし）を試す（``_build_full`` の ``koshi_alone``・2026-11-23 第 88 回）。作れない時は同じく
    ``koshi_only`` を添えて、もとの理由で聞く。
    opening_threshold: 案件の開口の下限（m²・``resolve_small_opening_threshold``）。垂壁・腰壁だけで作るのは、下・上の
    開口が下限を超える（もとの 1 枚＋開口でも開口を引く）時だけ"""
    columns, below, above, walls = list(columns), list(below), list(above), list(walls)
    got = _build_full(section, answer, columns=columns, below=below, above=above, walls=walls, floor_level=floor_level)
    if got["status"] == "ask" and got.get("code") in KOSHI_ONLY_CODES and answer.kind == "koshi":
        koshi = _build_full(section, answer, columns=columns, below=below, above=above, walls=walls,
                            floor_level=floor_level, koshi_alone=opening_threshold)
        if koshi["status"] == "ask":
            return {**got, "koshi_only": {k: v for k, v in koshi.items() if k != "status"}}
        return {**koshi, "koshi_only": {**koshi["koshi_only"], "full_code": got["code"]}}
    if got["status"] != "ask" or got.get("code") not in TARE_ONLY_CODES or answer.kind != "tare":
        return got
    tare = _build_tare_only(section, answer, columns=columns, below=below, above=above, walls=walls,
                            floor_level=floor_level, opening_threshold=opening_threshold)
    if tare["status"] == "ask":
        return {**got, "tare_only": {k: v for k, v in tare.items() if k != "status"}}
    return {**tare, "tare_only": {**tare["tare_only"], "full_code": got["code"]}}


def _build_full(section: WallSection, answer: WallAnswer, *, columns: list[Box], below: list[Box], above: list[Box],
                walls: list[Box], floor_level: float | None, koshi_alone: float | None = None) -> dict[str, Any]:
    """答えから 1 枚の壁＋開口の作る値を返す。作れない時は ``{"status": "ask", "code", "reason"}``。

    columns: 柱の箱。below: 壁の下にある部材（床板・梁・基礎梁・基礎）の箱。above: 壁の上にある部材（梁・床板）の箱。
    walls: 既にある壁の箱（重なれば作らない。答えの形を覆えば ``{"status": "covered", "code", "reason", "cover"}``、
    覆い切らない・はみ出す時は ``existing_wall`` で聞く。どちらも ``cover`` に片面の面積を付ける・``_existing_cover``）。floor_level: その階の床の高さ（FL・m・部材の箱と同じ座標）。
    腰壁の高さを FL から測る答え（``koshi_from="floor"``・既定）では要る（無ければ聞く）。

    作れる時: ``{"status": "build", "box", "wall": {pos_x, pos_y, pos_z, width, depth, height},
    "opening": {offset_x, offset_z, width, height} | None, "openings_read": bool, "inner": {...}}``。
    ``wall`` は部材の列の形（width は X の幅・depth は Y の幅）。開口は区間の幅いっぱい（offset_x=0）なので、
    壁のどちらの端を基準に測っても同じ位置になる。``koshi_datum`` は腰壁の高さの基準と、壁の下端の FL からの差
    （``bottom_from_floor``・m・負が FL より下。FL が無ければ None）。開口の offset_z は常に壁の下端から。
    koshi_alone: 案件の開口の下限（m²）を渡すと、上の面の高さが変わる時に腰壁の部分だけで作る（``_koshi_alone``・
    ``build_wall_from_answer`` が腰壁の答えの時だけ渡す）。作った時は ``koshi_only`` に上の開口を残す。
    """
    if answer.kind not in KINDS:
        return _ask("unknown_kind", f"壁の種類「{answer.kind}」を作れない")
    if answer.koshi_from not in KOSHI_FROM:
        return _ask("unknown_koshi_from", f"腰壁の高さの基準「{answer.koshi_from}」が分からない")
    if floor_level is not None and not math.isfinite(floor_level):
        floor_level = None          # 数でない FL は無いのと同じ（FL から測る腰壁だけが聞く）
    axis = section.axis
    if axis not in ("x", "y"):
        return _ask("unknown_axis", "区間の向きが分からない")
    t = section.thickness
    if not (math.isfinite(t) and t > TOL):
        return _ask("no_thickness", "壁の厚さが分からない")
    lo, hi = sorted((section.start, section.end))
    across = (section.line - t / 2, section.line + t / 2)
    columns, below, above, walls = list(columns), list(below), list(above), list(walls)

    # 1. 端: 壁の厚さの帯を横切る柱の面。端の通りの位置を中に含む柱の、区間の内側の面
    crossing = [c for c in columns if _overlap(*_across(c, axis), *across) > TOL]
    start_cols = [c for c in crossing if _along(c, axis)[0] - TOL <= lo <= _along(c, axis)[1] + TOL]
    end_cols = [c for c in crossing if _along(c, axis)[0] - TOL <= hi <= _along(c, axis)[1] + TOL]
    free_end: dict[str, Any] | None = None
    span = _answer_span(section, answer, lo, hi,
                        max(_along(c, axis)[1] for c in start_cols) if start_cols else None,
                        min(_along(c, axis)[0] for c in end_cols) if end_cols else None)
    if span is not None:
        # 一部だけの壁の答え: 答えの範囲で作る。柱の面に届かない端は空いた端（その端の柱は端にしない）
        if span.get("status") == "ask":
            return span
        if span["free_lo"]:
            start_cols = []
        if span["free_hi"]:
            end_cols = []
        a0, a1 = span["a0"], span["a1"]
    else:
        if not start_cols or not end_cols:
            missing = [name for name, cols in (("start", start_cols), ("end", end_cols)) if not cols]
            free = _free_end(section, lo, hi, start_cols, end_cols, crossing, walls, across) \
                if len(missing) == 1 else None
            if free is None or "why" in free:
                detail: dict[str, Any] = {"missing": missing}
                if free is not None:
                    detail["free_end"] = free
                return _ask("no_column_face", "区間の端に柱の面が無い（壁の端をどこまでにするかを聞く）", **detail)
            if free.get("clear") is False:
                return _ask("no_clear_length", "柱の面と帯の端の間に壁の長さが残らない", free_end=free["free_end"])
            free_end = free["free_end"]
        a0 = max(_along(c, axis)[1] for c in start_cols) if start_cols else free_end["at"]  # type: ignore[index]
        a1 = min(_along(c, axis)[0] for c in end_cols) if end_cols else free_end["at"]  # type: ignore[index]
    if a1 - a0 <= TOL:
        return _ask("no_clear_length", "柱の面の間に壁の長さが残らない")
    middle = [c for c in crossing if c not in start_cols and c not in end_cols
              and _overlap(*_along(c, axis), a0, a1) > TOL]
    if middle:
        return _ask("middle_column", "区間の途中に柱がある（柱の面ごとに分けて聞く）", count=len(middle))

    # 2. 上下: 壁の平面の矩形の真上・真下の面が、区間全体で 1 つの高さか
    footprint = _plan(axis, (a0, a1), across)
    # 端の柱の際の何も無い空き（柱の大きさより短い）は、面が柱の面まで続くとみなす（``_face_level`` の ends）
    ends = (_column_size(start_cols, axis), _column_size(end_cols, axis))
    z0, why0, levels0, gaps0 = _face_level(below, footprint, upper=False, axis=axis, ends=ends)
    steps: dict[str, Any] | None = None
    if z0 is None and why0 == "uneven" and answer.kind in STEPPED_BOTTOM_KINDS and (
            answer.kind == "full" or answer.koshi_from == "floor"):
        # 下の天端の段: 段の上の部材が一番低い天端まで届けば、一番低い天端から 1 枚で立てる（``_stepped_bottom``）。
        # 腰壁を壁の下端から測る答えは、どの天端から測るかが決まらないので聞く。垂壁は垂壁だけの形で作る
        stepped = _stepped_bottom(below, footprint, axis, ends)
        if stepped is not None:
            steps = {"from": round(stepped[0], ROUND), "levels": levels0}
            z0, gaps0 = stepped
    if z0 is None:
        return _ask("no_bottom" if why0 == "none" else "uneven_bottom",
                    "壁の下に床板・梁の天端が無い" if why0 == "none"
                    else "壁の下の天端の高さが区間の中で変わる（高さで分けて聞く）", levels=levels0, gaps=gaps0)
    uppers = [b for b in above if b.z0 > z0 + TOL]
    z1, why1, levels1, gaps1 = _face_level(uppers, footprint, upper=True, axis=axis, ends=ends)
    alone: dict[str, Any] | None = None
    if koshi_alone is not None and why1 == "uneven":
        # 腰壁の部分だけ（``_koshi_alone``）: 壁の上端を腰壁の上端にする。端の柱はその高さまで見る
        alone = _koshi_alone(answer, z0, floor_level, uppers, footprint, a1 - a0, koshi_alone)
        if alone["status"] == "ask":
            return alone
        z1, gaps1 = alone["top"], []
    if z1 is None:
        return _ask("no_top" if why1 == "none" else "uneven_top",
                    "壁の上に梁・床板の下端が無い" if why1 == "none"
                    else "壁の上の梁・床板の下端の高さが区間の中で変わる（高さで分けて聞く）", levels=levels1, gaps=gaps1)
    height = z1 - z0
    if height <= TOL:
        return _ask("no_clear_height", "床の天端と梁の下端の間に壁の高さが残らない")
    # 端の柱が壁の高さ全体にあるか（無い所は壁の端の面が空く）
    # 聞く材料: 端ごとに、柱の下端が壁の下端より上に空く量（below）・柱の上端が壁の上端に届かない量（above）（m・正が空き）
    # 柱の下端より下は、柱と梁の仕口の下端まで柱のコンクリートとみなす（``_joint_bottom``・閉じた所は joint_closed に残す）
    ends_z0 = [(name, c, _joint_bottom(c, below)) for name, cols in (("start", start_cols), ("end", end_cols))
               for c in cols]
    short = [{"end": name, "below": round(max(c0 - z0, 0.0), ROUND), "above": round(max(z1 - c.z1, 0.0), ROUND)}
             for name, c, c0 in ends_z0 if c0 > z0 + TOL or c.z1 < z1 - TOL]
    if short:
        return _ask("short_column", "端の柱が壁の高さ全体に無い", short=short,
                    inner={"bottom": round(z0, ROUND), "top": round(z1, ROUND)})
    joint_closed = [{"end": name, "from": round(c.z0, ROUND), "to": round(c0, ROUND)}
                    for name, c, c0 in ends_z0 if c.z0 > z0 + TOL]

    # 3. 開口（区間の幅いっぱい）
    length = a1 - a0
    opening: dict[str, float] | None = None
    if answer.kind != "full" and alone is None:
        heights: dict[str, float] = {}
        for name in {"koshi": ("koshi",), "tare": ("tare",), "koshi_tare": ("koshi", "tare")}[answer.kind]:
            value = answer.koshi if name == "koshi" else answer.tare
            if value is None or not _valid_height(value):
                return _ask("bad_height", "腰壁・垂壁の高さの答えが正の数でない", field=name)
            heights[name] = float(value)
        koshi, tare = heights.get("koshi", 0.0), heights.get("tare", 0.0)
        if "koshi" in heights and answer.koshi_from == "floor":
            # FL から測った腰壁の高さを、壁の下端からの高さに直す（壁の下端が FL−400 なら +0.4）
            if floor_level is None:
                return _ask("no_floor_level", "腰壁の高さを床（FL）から測るが、その階の床の高さが分からない")
            koshi = floor_level + koshi - z0
            if koshi <= TOL:
                return _ask("koshi_below_bottom", "FL から測った腰壁の上端が、壁の下端（下の部材の天端）以下",
                            bottom_from_floor=round(z0 - floor_level, ROUND))
        opening_height = height - koshi - tare
        if opening_height <= TOL:
            return _ask("no_opening_height", "腰壁と垂壁の高さの合計が、床の天端から梁の下端までの高さ以上",
                        inner_height=round(height, ROUND))
        opening = {"offset_x": 0.0, "offset_z": round(koshi, ROUND), "width": round(length, ROUND),
                   "height": round(opening_height, ROUND)}

    # 4. 既にある壁（AI が読んだ壁など）と二重に数えない（段A の A-4）。重なる壁があれば作らない。
    #    答えの形を覆っていれば「既にある壁で数えた」、覆い切らない・はみ出す時は量を付けて聞く
    cover = _existing_cover(walls, footprint, axis, (a0, a1), (z0, z1), opening)
    if cover is not None:
        if cover.pop("covered"):
            return {"status": "covered", "code": "existing_wall_covers",
                    "reason": "既にある壁が答えの壁の形を覆う（その壁で数えた・作らない）", "cover": cover}
        return _ask("existing_wall", "既にある壁と重なるが、答えの壁の形と合わない（作らずに聞く）", cover=cover)

    values = (a0, a1, *across) if axis == "x" else (*across, a0, a1)
    wall_box = Box(*(round(v, ROUND) for v in (*values, z0, z1)))
    extra: dict[str, Any] = {} if free_end is None else {"free_end": free_end}
    if span is not None:
        extra["range"] = span["mark"]           # 一部だけの壁の答えで作った範囲（根拠）
    if joint_closed:
        extra["joint_closed"] = joint_closed      # 端の柱の下端から仕口の下端まで閉じた所（根拠・作る値は変えない）
    if alone is not None:
        extra["koshi_only"] = alone["koshi_only"]  # 腰壁の部分だけで作った（上の開口・一番低い下端）
    if steps is not None:
        extra["bottom_steps"] = steps              # 下の天端の段の上に、一番低い天端から立てた（高さごとの割合）
    wall = {
        "pos_x": round((wall_box.x0 + wall_box.x1) / 2, ROUND), "pos_y": round((wall_box.y0 + wall_box.y1) / 2, ROUND),
        "pos_z": round((z0 + z1) / 2, ROUND), "width": round(wall_box.x1 - wall_box.x0, ROUND),
        "depth": round(wall_box.y1 - wall_box.y0, ROUND), "height": round(height, ROUND),
    }
    return {
        "status": "build", "box": wall_box, "wall": wall, "opening": opening,
        "openings_read": answer.kind != "full",
        "inner": {"length": round(length, ROUND), "height": round(height, ROUND),
                  "bottom": round(z0, ROUND), "top": round(z1, ROUND)},
        # 接する幅より細いすき間・端の柱の際の何も無い空き（end_gap）をつないだ所（下・上の面ごと。無ければ空）。
        # 作った壁の値は変えない・聞く時と同じ形
        "bridged": {"bottom": gaps0, "top": gaps1},
        "koshi_datum": {"from": answer.koshi_from,
                        "bottom_from_floor": None if floor_level is None else round(z0 - floor_level, ROUND)},
        # 区間の両端（小さい側 lo・大きい側 hi）の通りから壁の端までの内向きの長さ（m）と、その端が柱の面か
        # （False＝袖壁の帯の端・一部だけの答えの空いた端）。軸組図の下書きが一部だけの壁の範囲を出す物差し
        # （`wall_answer_sync.bay_faces`・2026-11-23 第 83 回）。作る値と根拠の印には入れない
        "ends": {"grid": round(hi - lo, ROUND),
                 "lo": {"face": round(a0 - lo, ROUND), "column": bool(start_cols)},
                 "hi": {"face": round(hi - a1, ROUND), "column": bool(end_cols)}},
        **extra,
    }


# 下の天端の段の上に一番低い天端から立てる壁の種類（``_stepped_bottom``）。垂壁は下の天端が数量に効かないので、
# 垂壁だけの形（``_build_tare_only``）で作る（開口の中に段の上の部材との重なりを作らない）
STEPPED_BOTTOM_KINDS = frozenset({"full", "koshi", "koshi_tare"})


# 床から梁の下までの 1 枚が作れない時に、腰壁の答えなら腰壁の部分だけで作り直す理由（上の面の高さが変わる）。
# 上に何も無い（no_top）は、上の開口の大きさが分からないので入れない
KOSHI_ONLY_CODES = frozenset({"uneven_top"})


def _koshi_alone(answer: WallAnswer, z0: float, floor_level: float | None, uppers: list[Box], footprint,
                 length: float, opening_threshold: float) -> dict[str, Any]:
    """腰壁の部分だけの壁（下の天端から腰壁の上端まで・開口なし）の上端（2026-11-23 第 88 回・垂壁だけの形の逆）。

    数量は、床から梁の下までの 1 枚＋その上の開口と同じになる時だけ作る:
    - 型枠: 1 枚＋開口は、両面から開口（下限を超える）を引いて 2 × 長さ × 腰壁の高さ。開口の見込は加算しない（通則(2)3)）。
      壁の上面は積算式 A・形の計算 B のどちらも数えない（A は壁に上面の式が無い・B は上面を除く）。上の梁・床板の底と
      端の柱の面の接続は、A・B とも壁の開口の空きを除いて測るので、腰壁だけの箱と同じ。体積も 長さ × 腰壁 × 厚さ。
    - そのため、上の開口（長さ × 腰壁の上端から上の部材の下端まで）が案件の開口の下限以下の時は作らない。上の下端の
      高さが区間の中で変わっても、開口は 1 か所の空きなので、一番低い下端で測る。
    - 腰壁の高さに入る上の部材（区間の途中の深い梁など）があれば聞く（一番低い下端が腰壁の上端以下＝開口の高さが無い）。
    戻り値: ``{"status": "top", "top", "koshi_only": {...}}`` か聞く理由"""
    if answer.koshi is None or not _valid_height(answer.koshi):
        return _ask("bad_height", "腰壁・垂壁の高さの答えが正の数でない", field="koshi")
    if answer.koshi_from == "floor":
        if floor_level is None:
            return _ask("no_floor_level", "腰壁の高さを床（FL）から測るが、その階の床の高さが分からない")
        top = floor_level + float(answer.koshi)
    else:
        top = z0 + float(answer.koshi)
    if top - z0 <= TOL:
        return _ask("koshi_below_bottom", "FL から測った腰壁の上端が、壁の下端（下の部材の天端）以下",
                    bottom_from_floor=None if floor_level is None else round(z0 - floor_level, ROUND))
    hits = [b for b in uppers if _plan_of(b).intersection(footprint).area > TOL * TOL]
    if not hits:
        return _ask("no_top", "壁の上に梁・床板の下端が無い（上の開口の大きさが分からない）")
    lowest = min(b.z0 for b in hits)
    opening_height = lowest - top
    if opening_height <= TOL:
        # 腰壁の答えが高すぎる・区間の途中の深い梁が腰壁の高さに入る（どちらも面ごとに分けて聞く）
        return _ask("no_opening_height", "腰壁の上端が、上の梁・床板の一番低い下端以上",
                    inner_height=round(lowest - z0, ROUND), inside=sum(1 for b in hits if b.z0 < top - TOL))
    if length * opening_height <= opening_threshold + 1e-9:
        return _ask("small_opening", "腰壁の上の開口が開口の下限以下（1 枚＋開口では開口を引かないので、壁の形を聞く）",
                    opening_m2=round(length * opening_height, 2))
    return {"status": "top", "top": top,
            "koshi_only": {"opening_above_m": round(opening_height, ROUND),
                           "opening_m2": round(length * opening_height, 2), "above_bottom": round(lowest, ROUND)}}


# 床から梁の下までの 1 枚が作れない時に、垂壁の答えなら垂壁の部分だけで作り直す理由（端の柱・下の面・上の面）
TARE_ONLY_CODES = frozenset({"no_column_face", "short_column", "no_bottom", "uneven_bottom", "no_top", "uneven_top",
                             "no_clear_height"})


def _end_members(members: list[Box], axis: str, across: tuple[float, float], lo: float, hi: float,
                 side: str) -> list[Box]:
    """区間の端（side）の通りの位置を中に含み、壁の厚さの帯を横切る部材のうち、区間の中ほどまで届かない物
    （端の柱・直交する梁。壁の上を壁の向きに走る梁は区間の全体に掛かるので入らない）"""
    at, mid = (lo if side == "start" else hi), (lo + hi) / 2
    out = []
    for b in members:
        a0, a1 = _along(b, axis)
        if _overlap(*_across(b, axis), *across) <= TOL or not (a0 - TOL <= at <= a1 + TOL):
            continue
        if (a1 < mid) if side == "start" else (a0 > mid):
            out.append(b)
    return out


def _inner_face(members: list[Box], axis: str, side: str) -> float:
    return max(_along(b, axis)[1] for b in members) if side == "start" else min(_along(b, axis)[0] for b in members)


def _build_tare_only(section: WallSection, answer: WallAnswer, *, columns: list[Box], below: list[Box],
                     above: list[Box], walls: list[Box], floor_level: float | None,
                     opening_threshold: float) -> dict[str, Any]:
    """垂壁の部分だけの壁（上の梁・床板の下端から、答えの垂壁の高さだけ下まで・開口なし）の作る値（2026-11-22・優先表 C5）。

    数量は、床から梁の下までの 1 枚＋その下の開口（``_build_full``）と同じになる時だけ作る:
    - 型枠: 1 枚＋開口は、両面から開口（下限を超える）を引いて 2 × 長さ × 垂壁の高さ。開口の見込は加算しない（通則(2)3)）。
      壁の底面は積算式 A・形の計算 B のどちらも数えない（A は壁に底面の式が無い・B は底面を梁と床板の系だけ数える）ので、
      垂壁だけの箱の下の面も数えない＝同じ。体積も 長さ × 垂壁の高さ × 厚さ で同じ。
    - そのため、下の開口（長さ × 垂壁の下端から下の部材の天端〈無ければ FL〉まで）が案件の開口の下限以下の時は作らない
      （1 枚＋開口では開口を引かないので数量が違う）。下の部材の天端の高さが区間の中で変わっても、開口は 1 か所の空き
      なので、一番高い天端で測る（一番小さい開口でも下限を超えれば、どの高さでも引く）。
    端: 壁の厚さの帯を横切る柱か、直交する梁・壁の面で、垂壁の高さの全体（上端から垂壁の下端まで）を覆う物。
    覆わない端・区間の途中で垂壁の高さに入る部材・既にある壁と重なる所は聞く（``_build_full`` と同じ決め）。"""
    if not _valid_height(answer.tare):
        return _ask("bad_height", "腰壁・垂壁の高さの答えが正の数でない", field="tare")
    if floor_level is not None and not math.isfinite(floor_level):
        floor_level = None
    axis, t = section.axis, section.thickness
    if axis not in ("x", "y") or not (math.isfinite(t) and t > TOL):
        return _ask("no_thickness", "壁の厚さが分からない")
    tare = float(answer.tare)  # type: ignore[arg-type]
    lo, hi = sorted((section.start, section.end))
    across = (section.line - t / 2, section.line + t / 2)
    candidates = columns + above + walls
    ends = {side: _end_members(candidates, axis, across, lo, hi, side) for side in ("start", "end")}
    # 一部だけの壁の答え（2026-11-23 第 82 回）: 答えの範囲で作り、端の面に届かない端は空いた端（端の部材を見ない）。
    # どちらの端からを省いた答えは、1 枚の形（``_build_full``）と同じく柱のある端で決める（直交する梁の面では決めない）
    if answer.length is not None and answer.from_end is None:
        with_column = [s for s in ("start", "end") if _end_members(columns, axis, across, lo, hi, s)]
        if len(with_column) == 1:
            start_is_lo = section.start <= section.end
            answer = replace(answer, from_end="start" if (with_column[0] == "start") == start_is_lo else "end")
    span = _answer_span(section, answer, lo, hi,
                        _inner_face(ends["start"], axis, "start") if ends["start"] else None,
                        _inner_face(ends["end"], axis, "end") if ends["end"] else None)
    if span is not None and span.get("status") == "ask":
        return span
    free = {"start": bool(span and span["free_lo"]), "end": bool(span and span["free_hi"])}
    ends = {s: ([] if free[s] else ends[s]) for s in ends}
    if any(not ends[s] and not free[s] for s in ends):
        return _ask("no_end_face", "垂壁の端に柱・直交する梁の面が無い",
                    missing=[s for s in ("start", "end") if not ends[s] and not free[s]])
    top = None
    for _ in range(2):          # 垂壁の高さを覆わない端の部材を外したら、上の面を測り直す（1 回だけ）
        a0 = span["a0"] if free["start"] else _inner_face(ends["start"], axis, "start")  # type: ignore[index]
        a1 = span["a1"] if free["end"] else _inner_face(ends["end"], axis, "end")  # type: ignore[index]
        if a1 - a0 <= TOL:
            return _ask("no_clear_length", "端の面の間に壁の長さが残らない")
        footprint = _plan(axis, (a0, a1), across)
        sizes = (_column_size(ends["start"], axis), _column_size(ends["end"], axis))
        top, why, levels, gaps = _face_level(above, footprint, upper=True, axis=axis, ends=sizes)
        if top is None:
            return _ask("no_top" if why == "none" else "uneven_top",
                        "壁の上に梁・床板の下端が無い" if why == "none"
                        else "壁の上の梁・床板の下端の高さが区間の中で変わる（高さで分けて聞く）", levels=levels, gaps=gaps)
        z0 = top - tare
        covering = {s: [b for b in ends[s] if b.z0 <= z0 + TOL and b.z1 >= top - TOL] for s in ends}
        if any(not covering[s] and not free[s] for s in ends):
            return _ask("end_not_covering", "垂壁の端の柱・梁が垂壁の高さの全体に無い",
                        missing=[s for s in ("start", "end") if not covering[s] and not free[s]])
        # 垂壁の高さに掛からない端の部材（下だけの短い柱など）は端の面にしない
        apart = {s: [b for b in ends[s] if _overlap(b.z0, b.z1, z0, top) > TOL] for s in ends}
        if all(len(apart[s]) == len(ends[s]) for s in ends):
            break
        ends = apart
    else:
        return _ask("no_end_face", "垂壁の端の面が決まらない")
    a0 = span["a0"] if free["start"] else _inner_face(ends["start"], axis, "start")  # type: ignore[index]
    a1 = span["a1"] if free["end"] else _inner_face(ends["end"], axis, "end")  # type: ignore[index]
    footprint = _plan(axis, (a0, a1), across)
    end_ids, wall_ids = {id(b) for s in ends for b in ends[s]}, {id(w) for w in walls}
    middle = [b for b in candidates if id(b) not in end_ids and _overlap(*_across(b, axis), *across) > TOL
              and _overlap(*_along(b, axis), a0, a1) > TOL and _overlap(b.z0, b.z1, z0, top) > TOL
              and id(b) not in wall_ids]
    if middle:
        return _ask("middle_member", "垂壁の区間の途中に柱・梁がある（面ごとに分けて聞く）", count=len(middle))
    hits = [b for b in below if _plan_of(b).intersection(footprint).area > TOL * TOL]
    bottom = max((b.z1 for b in hits), default=floor_level)
    if bottom is None:
        return _ask("no_bottom", "垂壁の下に床板・梁の天端も床の高さも無い（下の開口の大きさが分からない）")
    length = a1 - a0
    opening_height = z0 - bottom
    if opening_height <= TOL:
        return _ask("no_opening_height", "垂壁の下端が、下の床板・梁の天端以下",
                    inner_height=round(top - bottom, ROUND))
    if length * opening_height <= opening_threshold + 1e-9:
        return _ask("small_opening", "垂壁の下の開口が開口の下限以下（1 枚＋開口では開口を引かないので、壁の形を聞く）",
                    opening_m2=round(length * opening_height, 2))
    cover = _existing_cover(walls, footprint, axis, (a0, a1), (z0, top), None)
    if cover is not None:
        if cover.pop("covered"):
            return {"status": "covered", "code": "existing_wall_covers",
                    "reason": "既にある壁が答えの壁の形を覆う（その壁で数えた・作らない）", "cover": cover}
        return _ask("existing_wall", "既にある壁と重なるが、答えの壁の形と合わない（作らずに聞く）", cover=cover)
    values = (a0, a1, *across) if axis == "x" else (*across, a0, a1)
    wall_box = Box(*(round(v, ROUND) for v in (*values, z0, top)))
    height = top - z0
    wall = {
        "pos_x": round((wall_box.x0 + wall_box.x1) / 2, ROUND), "pos_y": round((wall_box.y0 + wall_box.y1) / 2, ROUND),
        "pos_z": round((z0 + top) / 2, ROUND), "width": round(wall_box.x1 - wall_box.x0, ROUND),
        "depth": round(wall_box.y1 - wall_box.y0, ROUND), "height": round(height, ROUND),
    }
    column_ids = {id(c) for c in columns}
    kinds = {s: ("free" if free[s] else "column" if any(id(b) in column_ids for b in ends[s]) else "member")
             for s in ends}
    extra: dict[str, Any] = {} if span is None else {"range": span["mark"]}
    return {
        "status": "build", "box": wall_box, "wall": wall, "opening": None, "openings_read": True,
        "inner": {"length": round(length, ROUND), "height": round(height, ROUND),
                  "bottom": round(z0, ROUND), "top": round(top, ROUND)},
        "bridged": {"bottom": [], "top": gaps},
        "koshi_datum": {"from": answer.koshi_from,
                        "bottom_from_floor": None if floor_level is None else round(z0 - floor_level, ROUND)},
        "tare_only": {"opening_below_m": round(opening_height, ROUND), "opening_m2": round(length * opening_height, 2),
                      "below_top": round(bottom, ROUND), "below_from": "member" if hits else "floor_level",
                      "ends": kinds},
        **extra,
    }
