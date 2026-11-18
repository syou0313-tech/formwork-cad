"""壁の質問の答えから、1 枚の壁＋開口の作る値を出す（残作業 04 の 2 段目・2026-11-18）。

決め（`docs/plans/2026-11-18-wall03-decisions.md` §1）:
- 区間ごとに **1 枚の壁**（柱の面から柱の面・床板等の天端から梁等の下端の内法ちょうど）＋**開口**で作る。
  腰壁・垂壁は開口の上下に残る部分として表す。壁が上位の部材と重なると、0.5㎡ を超える開口と併存した時に
  体積が計算の誤りになる（`estimation_service.py` の守り）ので、重なりは 0 にする。
- 内法が 1 つの箱にならない区間（端に柱の面が無い・区間の途中に柱がある・上や下の部材の面の高さが区間の中で変わる・
  既にある壁と重なる）は作らず、理由を付けて聞く。

答えの高さの測り方（質問の文と同じ。この関数の決め）:
- 腰壁の高さは、壁の下端（下の部材の天端）から上へ。
- 垂壁の高さは、壁の上端（上の部材の下端）から下へ。
- 全高は開口を作らない。開口を読んでいないので ``openings_read`` は False（帳票の未確定の文に出す側の材料）。

この関数は DB に触れない。座標はすべて同じ座標系の m（呼ぶ側が部材の箱と通りを揃えて渡す）。
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Iterable, Literal

from shapely.geometry import box as _rect
from shapely.ops import unary_union

TOL = 0.001          # 同じ面の高さ・接するとみなす差（m）。これより小さい重なり・すき間は面の一致として扱う
ROUND = 4            # 作る値の丸め（m・0.1mm。部材の位置の丸めと同じ）

Kind = Literal["full", "koshi", "tare", "koshi_tare"]
KINDS = ("full", "koshi", "tare", "koshi_tare")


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
    line は壁の厚さの中心の位置、start・end は区間の両端の通りの位置（端の柱の中に入っている位置）"""
    axis: Literal["x", "y"]
    line: float
    start: float
    end: float
    thickness: float


@dataclass(frozen=True)
class WallAnswer:
    kind: Kind
    koshi: float | None = None    # 腰壁の高さ（m・下端から）
    tare: float | None = None     # 垂壁の高さ（m・上端から）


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


def _face_level(boxes: list[Box], footprint, upper: bool) -> tuple[float | None, str | None]:
    """壁の平面の矩形の真上（upper）または真下の部材の面の高さ。面が矩形全体を 1 つの高さで覆わなければ None と理由"""
    hits = [b for b in boxes if _plan_of(b).intersection(footprint).area > TOL * TOL]
    if not hits:
        return None, "none"
    level = min(b.z0 for b in hits) if upper else max(b.z1 for b in hits)
    same = [b for b in hits if abs((b.z0 if upper else b.z1) - level) <= TOL]
    covered = unary_union([_plan_of(b) for b in same]).intersection(footprint).area
    if footprint.area - covered > TOL * TOL:
        return None, "uneven"
    return level, None


def _plan_of(b: Box):
    return _rect(b.x0, b.y0, b.x1, b.y1)


def _valid_height(value: float | None) -> bool:
    return value is not None and math.isfinite(value) and value > TOL


def build_wall_from_answer(section: WallSection, answer: WallAnswer, *, columns: Iterable[Box],
                           below: Iterable[Box], above: Iterable[Box],
                           walls: Iterable[Box] = ()) -> dict[str, Any]:
    """答えから 1 枚の壁＋開口の作る値を返す。作れない時は ``{"status": "ask", "code", "reason"}``。

    columns: 柱の箱。below: 壁の下にある部材（床板・梁・基礎梁・基礎）の箱。above: 壁の上にある部材（梁・床板）の箱。
    walls: 既にある壁の箱（重なれば作らない）。

    作れる時: ``{"status": "build", "box", "wall": {pos_x, pos_y, pos_z, width, depth, height},
    "opening": {offset_x, offset_z, width, height} | None, "openings_read": bool, "inner": {...}}``。
    ``wall`` は部材の列の形（width は X の幅・depth は Y の幅）。開口は区間の幅いっぱい（offset_x=0）なので、
    壁のどちらの端を基準に測っても同じ位置になる。
    """
    if answer.kind not in KINDS:
        return _ask("unknown_kind", f"壁の種類「{answer.kind}」を作れない")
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
    if not start_cols or not end_cols:
        return _ask("no_column_face", "区間の端に柱の面が無い（壁の端をどこまでにするかを聞く）",
                    missing=[name for name, cols in (("start", start_cols), ("end", end_cols)) if not cols])
    a0 = max(_along(c, axis)[1] for c in start_cols)
    a1 = min(_along(c, axis)[0] for c in end_cols)
    if a1 - a0 <= TOL:
        return _ask("no_clear_length", "柱の面の間に壁の長さが残らない")
    middle = [c for c in crossing if c not in start_cols and c not in end_cols
              and _overlap(*_along(c, axis), a0, a1) > TOL]
    if middle:
        return _ask("middle_column", "区間の途中に柱がある（柱の面ごとに分けて聞く）", count=len(middle))

    # 2. 上下: 壁の平面の矩形の真上・真下の面が、区間全体で 1 つの高さか
    footprint = _plan(axis, (a0, a1), across)
    z0, why0 = _face_level(below, footprint, upper=False)
    if z0 is None:
        return _ask("no_bottom" if why0 == "none" else "uneven_bottom",
                    "壁の下に床板・梁の天端が無い" if why0 == "none"
                    else "壁の下の天端の高さが区間の中で変わる（高さで分けて聞く）")
    z1, why1 = _face_level([b for b in above if b.z0 > z0 + TOL], footprint, upper=True)
    if z1 is None:
        return _ask("no_top" if why1 == "none" else "uneven_top",
                    "壁の上に梁・床板の下端が無い" if why1 == "none"
                    else "壁の上の梁・床板の下端の高さが区間の中で変わる（高さで分けて聞く）")
    height = z1 - z0
    if height <= TOL:
        return _ask("no_clear_height", "床の天端と梁の下端の間に壁の高さが残らない")
    # 端の柱が壁の高さ全体にあるか（無い所は壁の端の面が空く）
    for c in start_cols + end_cols:
        if c.z0 > z0 + TOL or c.z1 < z1 - TOL:
            return _ask("short_column", "端の柱が壁の高さ全体に無い")

    # 3. 既にある壁と重ならないか
    for w in walls:
        if (_plan_of(w).intersection(footprint).area > TOL * TOL
                and _overlap(w.z0, w.z1, z0, z1) > TOL):
            return _ask("existing_wall", "既にある壁と重なる（作らずに聞く）")

    # 4. 開口（区間の幅いっぱい）
    length = a1 - a0
    opening: dict[str, float] | None = None
    if answer.kind != "full":
        heights: dict[str, float] = {}
        for name in {"koshi": ("koshi",), "tare": ("tare",), "koshi_tare": ("koshi", "tare")}[answer.kind]:
            value = answer.koshi if name == "koshi" else answer.tare
            if value is None or not _valid_height(value):
                return _ask("bad_height", "腰壁・垂壁の高さの答えが正の数でない", field=name)
            heights[name] = float(value)
        koshi, tare = heights.get("koshi", 0.0), heights.get("tare", 0.0)
        opening_height = height - koshi - tare
        if opening_height <= TOL:
            return _ask("no_opening_height", "腰壁と垂壁の高さの合計が、床の天端から梁の下端までの高さ以上",
                        inner_height=round(height, ROUND))
        opening = {"offset_x": 0.0, "offset_z": round(koshi, ROUND), "width": round(length, ROUND),
                   "height": round(opening_height, ROUND)}

    values = (a0, a1, *across) if axis == "x" else (*across, a0, a1)
    wall_box = Box(*(round(v, ROUND) for v in (*values, z0, z1)))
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
    }
