"""設備基礎の質問の答えで部材を作る（優先表 C5・2026-11-22・決定 10「設備基礎は外さず寸法を聞いて入れる」）。

見張り「設備基礎がありません」（expected_items）に、人が階・幅・奥行・高さ・個数を答えると、設備基礎の部材
（型 FND・区分 location_type=EQUIPMENT_FOUNDATION）を作る。作る口は api/watch.py の「直す」。ここは置き場所を決める部品。

位置は図面から読んでいない（設備基礎の注記は意匠図にあり、注記の数は基礎の数と限らない＝描き方の知識 47）。
そのため、ほかの部材に接しない所に仮に置く。接すると、隣の柱・壁の側面の接続部の控除が変わる（積算の計算は
部材の箱どうしの接し方で控除を決める）。設備基礎そのものの型枠は「周長×高さ」で、位置によらない
（estimation_service._calc_foundation）。置く所: その階の床板の外形の箱の中で、設備基礎の高さの範囲に重なる部材
（柱・壁・立上りなど。床の高さより下の床板・梁は重ならない）から GAP_M 離れた所。入らなければ建物の外に並べる。
"""
from __future__ import annotations

from typing import Iterable

from shapely import affinity
from shapely.geometry import Point, box
from shapely.ops import nearest_points, unary_union

KEY = "expected_equipment"
PART = "equipment"
GAP_M = 0.3            # ほかの部材との間（接しないための余裕）
OUTSIDE_GAP_M = 1.0    # 建物の外に並べる時の間
MAX_BLOCKS = 300       # 1 回の答えで作る数の上限
_EPS = 1e-6

Rect = tuple[float, float, float, float]   # (x0, y0, x1, y1)


def overlaps_height(z0: float, z1: float, low: float, high: float) -> bool:
    """高さの範囲が重なるか（端が触れるだけは重ならない。床の上に載る設備基礎と、天端が床の梁・床板を分ける）"""
    return min(z1, high) - max(z0, low) > _EPS


def bounds_of(rects: Iterable[Rect]) -> Rect | None:
    rects = list(rects)
    if not rects:
        return None
    return (min(r[0] for r in rects), min(r[1] for r in rects), max(r[2] for r in rects), max(r[3] for r in rects))


def _centers_region(free, width: float, depth: float):
    """幅×奥行の箱が free の中に収まる中心の範囲（箱で削る。free は軸に沿った箱の組み合わせなので正しく削れる）"""
    if free.is_empty:
        return free
    scaled = affinity.scale(free, 1.0 / width, 1.0 / depth, origin=(0, 0))
    eroded = scaled.buffer(-0.5 + _EPS, join_style=2)   # 角を保つ（箱の削り）
    if eroded.is_empty:
        return eroded
    return affinity.scale(eroded, width, depth, origin=(0, 0))


def place_blocks(sizes: list[tuple[float, float]], obstacles: list[Rect], area: Rect | None,
                 gap: float = GAP_M) -> list[tuple[float, float, bool]]:
    """設備基礎の中心を決める。sizes は [(幅, 奥行)]（作る順）・obstacles は避ける部材の平面の箱・area は置く範囲。

    返す [(中心 x, 中心 y, 範囲の中か)]。範囲の中に入らない物は範囲（無ければ避ける部材）の外の +x 側に並べる。
    先に置いた設備基礎も、次の設備基礎の避ける物に入れる。決まった入力に決まった答え（範囲の左下に近い所から）"""
    placed: list[tuple[float, float, bool]] = []
    blocked = [box(r[0] - gap, r[1] - gap, r[2] + gap, r[3] + gap) for r in obstacles]
    outer = bounds_of(([area] if area else []) + list(obstacles))
    outside_x = (outer[2] if outer else 0.0) + OUTSIDE_GAP_M
    outside_y = outer[1] if outer else 0.0
    for width, depth in sizes:
        center = None
        if area is not None:
            free = box(*area)
            if blocked:
                free = free.difference(unary_union(blocked))
            region = _centers_region(free, width, depth)
            if not region.is_empty:
                point = nearest_points(region, Point(area[0], area[1]))[0]
                center = (round(point.x, 4), round(point.y, 4), True)
        if center is None:
            center = (round(outside_x + width / 2, 4), round(outside_y + depth / 2, 4), False)
            outside_x += width + OUTSIDE_GAP_M
        placed.append(center)
        x, y = center[0], center[1]
        blocked.append(box(x - width / 2 - gap, y - depth / 2 - gap, x + width / 2 + gap, y + depth / 2 + gap))
    return placed


def size_text(width_m: float, depth_m: float, height_m: float) -> str:
    """「600×600×H600」（mm）"""
    return f"{round(width_m * 1000):d}×{round(depth_m * 1000):d}×H{round(height_m * 1000):d}"
