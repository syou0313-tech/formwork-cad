"""伏図の輪郭線と柱面から、建物の実寸でスパンを組み立てる。"""
from __future__ import annotations

import math
from collections import defaultdict

from . import s2_grid, s2_overlay

AXES = ("X", "Y")
PAIR_MAX_WIDTH_MM = 2500.0
PAIR_MIN_OVERLAP = 0.8
FACE_TOLERANCE_MM = s2_overlay.OVERLAY_TOL_MM
ANGLE_TOLERANCE_DEG = s2_grid.ANGLE_TOL_DEG


def dot(point, vector):
    return point[0] * vector[0] + point[1] * vector[1]


def normal(direction):
    return -direction[1], direction[0]


def point_at(direction, along, across):
    x, y = direction
    return round(x * along - y * across, 4), round(y * along + x * across, 4)


def difference(a, b):
    return abs((a - b + 90) % 180 - 90)


def angle(direction):
    return math.degrees(math.atan2(direction[1], direction[0])) % 180


def corners(box):
    return [(box[i], box[j]) for i, j in ((0, 1), (0, 3), (2, 1), (2, 3))]


def box_of(points):
    xs, ys = zip(*points)
    return [min(xs), min(ys), max(xs), max(ys)]


def valid_grids(grids):
    return set(grids) == set(AXES) and all(
        len(values) >= 2 and len(set(values.values())) == len(values)
        and all(isinstance(n, str) and n and type(v) in (float, int) and math.isfinite(v)
                for n, v in values.items())
        for values in grids.values()
    )


def grid_interval(points, grids, tolerance=FACE_TOLERANCE_MM):
    """線全体を囲む一つの通り芯区間を求める。複数の升をまたぐ時は未確定。"""
    if not points or not valid_grids(grids):
        return None
    region = box_of(points)
    result = {}
    for i, name in enumerate(AXES):
        low, high = region[i], region[i + 2]
        rows = sorted((at, label) for label, at in grids[name].items())
        on_line = [label for at, label in rows if max(abs(at - low), abs(at - high)) <= tolerance]
        if len(on_line) == 1:
            result[name] = on_line
            continue
        centre = (low + high) / 2
        choices = [
            [a, b] for (start, a), (stop, b) in zip(rows, rows[1:])
            if start < centre < stop and start - tolerance <= low <= high <= stop + tolerance
        ]
        if len(choices) != 1:
            return None
        result[name] = choices[0]
    return result


def _rails(segments, hidden):
    groups = defaultdict(list)
    for i, line in enumerate(segments):
        if line[5] and i not in hidden:
            continue
        a, b = tuple(line[:2]), tuple(line[2:4])
        if a == b:
            continue
        direction = angle((b[0] - a[0], b[1] - a[1]))
        parallel = next((key for key in groups if difference(key, direction) <= ANGLE_TOLERANCE_DEG), direction)
        groups[parallel].append((i, a, b, tuple(line[4:])))
    return groups


def _pairs(segments, max_width, min_overlap, rejected=None, hidden=()):
    for degree, lines in _rails(segments, hidden).items():
        theta = math.radians(degree)
        direction = (round(math.cos(theta), 10), round(math.sin(theta), 10))
        cross = normal(direction)
        rails = []
        for i, a, b, style in lines:
            low, high = sorted([dot(a, direction), dot(b, direction)])
            rails.append(((dot(a, cross) + dot(b, cross)) / 2, low, high, i, style))
        rails.sort()
        for i, (near, a, b, src, style) in enumerate(rails):
            for j in range(i + 1, len(rails)):
                far, c, d, other, other_style = rails[j]
                width = far - near
                low, high = max(a, c), min(b, d)
                overlap = high - low
                comparable = width > 0 and style == other_style and overlap > 0
                reason = ("探索する幅の上限を超えた" if width > max_width
                          else "長手方向の重なりが不足" if overlap < min_overlap * min(b - a, d - c) else None)
                if comparable and reason and rejected is not None:
                    data = rejected.setdefault(src, {"件数": 0, "候補": [], "幅の上限_mm": max_width,
                                                     "必要な重なりの割合": min_overlap, "幅_mm": width,
                                                     "最初の相手": other, "重なり_mm": overlap, "理由": reason})
                    data["件数"] += 1
                    data["候補"].append({"相手": other, "幅_mm": width, "重なり_mm": overlap, "理由": reason})
                if width > max_width and rejected is None:
                    break
                if not comparable or reason:
                    continue
                yield direction, (near, far), (low, high), (src, other)


def _cuts(direction, band, interval, supports, tolerance):
    low, high = interval
    middle = sum(band) / 2
    cross = normal(direction)
    cuts = []
    for support in supports:
        pts = corners(support["bbox_mm"])
        xs = [dot(p, direction) for p in pts]
        ys = [dot(p, cross) for p in pts]
        a, b = min(xs), max(xs)
        if min(ys) - tolerance <= band[0] <= middle <= band[1] <= max(ys) + tolerance and a < high and b > low:
            cuts.append((max(a, low), min(b, high), (a + b) / 2, support["番号"]))
    return sorted(cuts)


def find_spans(segments, grids, supports=(), *, tolerance=FACE_TOLERANCE_MM,
               max_width=PAIR_MAX_WIDTH_MM, min_overlap=PAIR_MIN_OVERLAP, rejected=None, hidden=()):
    """同じ描き方の平行線を重なりで対にし、根拠のある柱の位置で線を切る。"""
    spans = []
    for vector, band, (first, last), sources in _pairs(segments, max_width, min_overlap, rejected, hidden):
        cuts = _cuts(vector, band, (first, last), supports, tolerance)
        previous = (first, first, None)
        for left, right, centre, support in [*cuts, (last, last, last, None)]:
            start, start_centre, start_support = previous
            if start < left:
                path = tuple(tuple(point_at(vector, stop, side) for stop in (start, left)) for side in band)
                middle = sum(band) / 2
                axis = [point_at(vector, stop, middle) for stop in (start_centre, centre)]
                spans.append({"番号": f"{sources[0] + 1}-{sources[1] + 1}-{len(spans) + 1}",
                              "向き": vector, "範囲": (start, left), "両側": band, "幅_mm": band[1] - band[0],
                              "線の番号": set(sources), "両側の線番号": sources, "引出線": set(),
                              "支えの記録": [n for n in (start_support, support) if n],
                              "線の端_mm": path, "通り芯の区間": grid_interval(axis, grids, tolerance)})
            if right >= start:
                previous = (right, centre, support)
    return spans


def column_faces(segments, columns, *, tolerance=FACE_TOLERANCE_MM):
    """閉じた原線の四辺を探す。梁の線が横切っても柱の外周を保つ。"""
    from shapely.geometry import LineString
    from shapely.ops import unary_union

    if not columns:
        return []
    horizontal, vertical = defaultdict(list), defaultdict(list)
    for stroke in segments:
        x, y, u, v = stroke[:4]
        if stroke[5] or (x, y) == (u, v):
            continue
        if y == v:
            horizontal[y].append(LineString([(x, y), (u, v)]))
        elif x == u:
            vertical[x].append(LineString([(x, y), (u, v)]))
    h_rails = {at: unary_union(lines) for at, lines in horizontal.items()}
    v_rails = {at: unary_union(lines) for at, lines in vertical.items()}

    def extent_pairs(rails, at, size):
        starts = [v for v in rails if at - size - tolerance <= v < at + tolerance]
        ends = [v for v in rails if at - tolerance < v <= at + size + tolerance]
        return [(start, stop) for start in starts for stop in ends
                if start < stop and abs(stop - start - size) <= tolerance]

    found = []
    for column in columns:
        dims = column["断面"]
        width, depth = dims.get("幅_mm"), dims.get("せい_mm")
        if not width or not depth:
            continue
        px, py = column["位置_mm"]
        hits = set()
        for dw, dd in {(width, depth), (depth, width)}:
            for x, u in extent_pairs(v_rails, px, dw):
                for y, v in extent_pairs(h_rails, py, dd):
                    sides = ((h_rails[y], (x, y), (u, y)), (h_rails[v], (x, v), (u, v)),
                             (v_rails[x], (x, y), (x, v)), (v_rails[u], (u, y), (u, v)))
                    if all(rail.covers(LineString([a, b])) for rail, a, b in sides):
                        hits.add((x, y, u, v))
        if len(hits) == 1:
            found.append({"番号": column["番号"], "bbox_mm": hits.pop()})
    return found
