"""梁で囲まれた区画（床板の候補）を、梁の位置から求める（2026-11-11）。AI も DB も使わない。

伏図では、床板の符号は一部の区画にしか書かれていない（「特記なき限り、スラブは S15 とする」）。
符号の無い床板を AI に 1 枚ずつ答えさせる代わりに、読み取った梁（通り芯上の大梁・小梁・壁）で平面を区切り、
四方を梁で閉じられた区画を床板の候補にする。

考え方（梁はすべて X 方向か Y 方向。斜めの梁は扱わない）:
  1. 梁の芯の位置と端の位置で、平面を格子に切る
  2. 隣り合う格子の間に梁があれば「仕切られている」。無ければ同じ区画
  3. 外側（梁の無い縁）へつながった区画は、床板の候補にしない（建物の外・片持ちの先）
  4. 残った区画を長方形に分ける（L 字の区画は複数の長方形になる）

梁が 1 本読めていないと、隣の区画とつながって 1 つの大きな区画になる（面積の合計は変わらない）。
外周の梁が読めていないと、その区画は外へつながり候補から外れる（＝拾い漏れ。件数で分かるようにするのは呼び出し側）。
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Segment:
    """梁・壁の芯の線分（実寸 m）。direction は延びる向き（"X" か "Y"）"""
    direction: str
    across: float   # 直交する向きの位置（X 方向の梁なら y、Y 方向の梁なら x）
    start: float    # 延びる向きの始点
    end: float      # 延びる向きの終点


@dataclass(frozen=True)
class Bay:
    """梁で閉じられた区画の長方形 1 つ（実寸 m）。region は元の区画の番号（L 字などは同じ番号の長方形が複数）"""
    x0: float
    y0: float
    x1: float
    y1: float
    region: int

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def depth(self) -> float:
        return self.y1 - self.y0

    @property
    def area(self) -> float:
        return self.width * self.depth

    def contains(self, x: float, y: float, margin: float = 0.0) -> bool:
        return self.x0 - margin <= x <= self.x1 + margin and self.y0 - margin <= y <= self.y1 + margin


def _cluster(values: list[tuple[float, bool]], tolerance: float) -> list[tuple[float, list[float]]]:
    """近い値をまとめる。代表の値は、梁の芯（True）があればその平均、無ければ端の値の平均"""
    groups: list[list[tuple[float, bool]]] = []
    for value, is_axis in sorted(values):
        if groups and value - groups[-1][0][0] <= tolerance:
            groups[-1].append((value, is_axis))
        else:
            groups.append([(value, is_axis)])
    result = []
    for group in groups:
        axes = [value for value, is_axis in group if is_axis]
        chosen = axes or [value for value, _ in group]
        result.append((sum(chosen) / len(chosen), [value for value, _ in group]))
    return result


def find_bays(segments: list[Segment], tolerance: float = 0.3, min_side: float = 0.5) -> list[Bay]:
    """梁の線分から、四方を梁で閉じられた区画を求める。

    tolerance: この長さ以内の位置のずれは同じ位置とみなす（図から読んだ端の位置の誤差。m）
    min_side:  これより細い長方形は区画にしない（並んだ 2 本の梁の間など）
    """
    grid = _regions(segments, tolerance)
    if grid is None:
        return []
    return _closed_bays(*grid, min_side=min_side)


def find_bays_and_open_regions(segments: list[Segment], tolerance: float = 0.3,
                               min_side: float = 0.5) -> tuple[list[Bay], dict[str, float | int | bool]]:
    """find_bays と find_open_regions を 1 回の格子で求める（読取が両方を使う）"""
    grid = _regions(segments, tolerance)
    if grid is None:
        return [], {"regions": 0, "area_m2": 0.0, "grid_too_small": True}
    return _closed_bays(*grid, min_side=min_side), _open_summary(*grid)


def find_open_regions(segments: list[Segment], tolerance: float = 0.3) -> dict[str, float | int | bool]:
    """外へつながった（閉じない）区画の数と面積（m²）。find_bays が床板の候補にしない所（黙って捨てない・2026-11-12）。

    面積は梁の格子の升目の和で、建物の外（L 字の欠け・跳ね出し）も含む。grid_too_small は、梁が少なく
    格子を作れなかった（区画を 1 つも求められなかった）こと。
    """
    grid = _regions(segments, tolerance)
    if grid is None:
        return {"regions": 0, "area_m2": 0.0, "grid_too_small": True}
    return _open_summary(*grid)


def _open_summary(xs, ys, region_of, open_regions) -> dict[str, float | int | bool]:
    area = sum((xs[i + 1] - xs[i]) * (ys[j + 1] - ys[j]) for (i, j), region in region_of.items() if region in open_regions)
    return {"regions": len(open_regions), "area_m2": round(area, 2), "grid_too_small": False}


def _regions(segments: list[Segment], tolerance: float):
    """梁で仕切った格子の升目を区画にまとめる。(xs, ys, 升目→区画, 外へつながった区画) か、格子が作れなければ None"""
    usable = [Segment(s.direction, s.across, min(s.start, s.end), max(s.start, s.end))
              for s in segments if s.direction in ("X", "Y") and abs(s.end - s.start) > tolerance]
    if not usable:
        return None
    x_values = [(s.across, True) for s in usable if s.direction == "Y"]
    x_values += [(v, False) for s in usable if s.direction == "X" for v in (s.start, s.end)]
    y_values = [(s.across, True) for s in usable if s.direction == "X"]
    y_values += [(v, False) for s in usable if s.direction == "Y" for v in (s.start, s.end)]
    x_groups, y_groups = _cluster(x_values, tolerance), _cluster(y_values, tolerance)
    xs, ys = [g[0] for g in x_groups], [g[0] for g in y_groups]
    if len(xs) < 2 or len(ys) < 2:
        return None

    def snap(value: float, groups: list[tuple[float, list[float]]]) -> int:
        return min(range(len(groups)), key=lambda i: abs(groups[i][0] - value))

    # 梁が通っている格子の辺。wall_x[i] は x = xs[i] の縦の辺のうち、梁がある j（ys[j]〜ys[j+1]）の集合
    wall_x: list[set[int]] = [set() for _ in xs]
    wall_y: list[set[int]] = [set() for _ in ys]
    for s in usable:
        if s.direction == "Y":
            i, j0, j1 = snap(s.across, x_groups), snap(s.start, y_groups), snap(s.end, y_groups)
            wall_x[i].update(range(min(j0, j1), max(j0, j1)))
        else:
            j, i0, i1 = snap(s.across, y_groups), snap(s.start, x_groups), snap(s.end, x_groups)
            wall_y[j].update(range(min(i0, i1), max(i0, i1)))

    nx, ny = len(xs) - 1, len(ys) - 1
    region_of: dict[tuple[int, int], int] = {}
    open_regions: set[int] = set()
    regions = 0
    for start in ((i, j) for i in range(nx) for j in range(ny)):
        if start in region_of:
            continue
        region = regions
        regions += 1
        region_of[start] = region
        stack = [start]
        while stack:
            i, j = stack.pop()
            # 左・右・下・上の隣。間の辺に梁が無ければ同じ区画。格子の外へ出られたら「外へつながった区画」
            for ni, nj, blocked in ((i - 1, j, j in wall_x[i]), (i + 1, j, j in wall_x[i + 1]),
                                    (i, j - 1, i in wall_y[j]), (i, j + 1, i in wall_y[j + 1])):
                if blocked:
                    continue
                if not (0 <= ni < nx and 0 <= nj < ny):
                    open_regions.add(region)
                elif (ni, nj) not in region_of:
                    region_of[(ni, nj)] = region
                    stack.append((ni, nj))
    return xs, ys, region_of, open_regions


def _closed_bays(xs: list[float], ys: list[float], region_of: dict[tuple[int, int], int], open_regions: set[int],
                 min_side: float) -> list[Bay]:
    nx, ny = len(xs) - 1, len(ys) - 1
    # 閉じた区画を長方形に分ける: 行ごとに横へつながる並びを取り、上下で同じ幅の並びをつなぐ
    bays: list[Bay] = []
    numbering: dict[int, int] = {}
    for region in sorted(set(region_of.values()) - open_regions):
        cells = {cell for cell, r in region_of.items() if r == region}
        strips: dict[tuple[int, int], list[int]] = {}       # (i0, i1) → その幅の並びがある行
        for j in range(ny):
            i = 0
            while i < nx:
                if (i, j) in cells:
                    i0 = i
                    while i < nx and (i, j) in cells:
                        i += 1
                    strips.setdefault((i0, i), []).append(j)
                else:
                    i += 1
        for (i0, i1), rows in sorted(strips.items()):
            first = previous = rows[0]
            for j in rows[1:] + [None]:
                if j is not None and j == previous + 1:
                    previous = j
                    continue
                bay = Bay(x0=xs[i0], y0=ys[first], x1=xs[i1], y1=ys[previous + 1],
                          region=numbering.setdefault(region, len(numbering)))
                if bay.width >= min_side and bay.depth >= min_side:
                    bays.append(bay)
                if j is not None:
                    first = previous = j
    return bays
