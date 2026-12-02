"""伏図の輪郭線と柱面から、建物の実寸でスパンを組み立てる。"""
from __future__ import annotations

import math
from collections import defaultdict

from . import s2_grid, s2_overlay

AXES = ("X", "Y")
PAIR_MAX_WIDTH_MM = 2500.0
PAIR_MIN_OVERLAP = 0.8
PAIR_DIAGNOSTIC_GAP_MM = 600.0
PAIR_EXTRA_EVIDENCE_PER_LINE = 3
FACE_TOLERANCE_MM = s2_overlay.OVERLAY_TOL_MM
ANGLE_TOLERANCE_DEG = s2_grid.ANGLE_TOL_DEG
COORDINATE_EPSILON_MM = 1e-6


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


def grid_interval(points, grids, tolerance=FACE_TOLERANCE_MM, *, supported_ends=False):
    """両端の柱面で裏付けた時は、途中に柱の無い通りをまたいでよい。"""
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
        if not choices and supported_ends:
            starts = [label for at, label in rows if abs(at - low) <= tolerance]
            stops = [label for at, label in rows if abs(at - high) <= tolerance]
            if len(starts) == len(stops) == 1 and starts != stops:
                choices = [[starts[0], stops[0]]]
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
    extra = defaultdict(int)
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
                required = min_overlap * min(b - a, d - c)
                reason = ("探索する幅の上限を超えた" if width > max_width
                          else "長手方向の重なりが不足" if overlap < required else None)
                diagnostic = None
                if rejected is not None and 0 < width <= max_width and extra[src] < PAIR_EXTRA_EVIDENCE_PER_LINE:
                    if style != other_style and overlap >= required:
                        diagnostic = "線種・線の太さ・色が異なる"
                    elif src in hidden and other in hidden and -PAIR_DIAGNOSTIC_GAP_MM <= overlap <= 0:
                        diagnostic = "破線の長手方向の重なりがない"
                held = reason if comparable else diagnostic
                if held and rejected is not None:
                    data = rejected.setdefault(src, {"件数": 0, "候補": [], "幅の上限_mm": max_width,
                                                     "必要な重なりの割合": min_overlap, "幅_mm": width,
                                                     "最初の相手": other, "重なり_mm": overlap, "理由": held})
                    data["件数"] += 1
                    data["候補"].append({"相手": other, "幅_mm": width, "重なり_mm": overlap, "理由": held})
                    if diagnostic:
                        extra[src] += 1
                if width > max_width and rejected is None:
                    break
                if not comparable or reason:
                    continue
                yield direction, (near, far), ((a, b), (c, d)), (src, other)


def _face_hits(ring, across):
    hits = []
    for index, ((a, b), (c, d)) in enumerate(zip(ring, ring[1:] + ring[:1])):
        if b != d and min(b, d) <= across <= max(b, d):
            hits.append((a + (c - a) * (across - b) / (d - b), index))
    return sorted(hits)


def _cuts(direction, band, limits, supports):
    cross = normal(direction)
    low, high = max(a for a, _ in limits), min(b for _, b in limits)
    cuts = []
    for support in supports:
        points = support.get("外周_mm")
        if not points:
            x, y, u, v = support["bbox_mm"]
            points = [(x, y), (u, y), (u, v), (x, v)]
        ring = [(dot(p, direction), dot(p, cross)) for p in points]
        if (max(p[0] for p in ring) < low - COORDINATE_EPSILON_MM
                or min(p[0] for p in ring) > high + COORDINATE_EPSILON_MM):
            continue
        intersections = [_face_hits(ring, across) for across in band]
        if any(len(hits) < 2 or hits[-1][0] - hits[0][0] <= COORDINATE_EPSILON_MM
               for hits in intersections):
            continue
        if (intersections[0][0][1] != intersections[1][0][1]
                or intersections[0][-1][1] != intersections[1][-1][1]):
            continue
        left = tuple(max(a, hits[0][0]) for (a, _), hits in zip(limits, intersections))
        right = tuple(min(b, hits[-1][0]) for (_, b), hits in zip(limits, intersections))
        if all(a <= b + COORDINATE_EPSILON_MM for a, b in zip(left, right)):
            centre = sum(p[0] for p in ring) / len(ring)
            cuts.append((left, right, centre, support["番号"]))
    return sorted(cuts)


def find_spans(segments, grids, supports=(), *, tolerance=FACE_TOLERANCE_MM,
               max_width=PAIR_MAX_WIDTH_MM, min_overlap=PAIR_MIN_OVERLAP, rejected=None, hidden=()):
    """同じ描き方の平行線を対にし、柱面に当たる点で各線を切る。"""
    spans = []
    for vector, band, limits, sources in _pairs(segments, max_width, min_overlap, rejected, hidden):
        first, last = max(a for a, _ in limits), min(b for _, b in limits)
        cuts = _cuts(vector, band, limits, supports)
        previous = ((first, first), first, None)
        for left, right, centre, support in [*cuts, ((last, last), (last, last), last, None)]:
            start, start_centre, start_support = previous
            if all(b - a > COORDINATE_EPSILON_MM for a, b in zip(start, left)):
                path = tuple((point_at(vector, a, side), point_at(vector, b, side))
                             for a, b, side in zip(start, left, band))
                middle = sum(band) / 2
                axis = [point_at(vector, stop, middle) for stop in (start_centre, centre)]
                interval = grid_interval(axis, grids, tolerance,
                                         supported_ends=bool(start_support and support))
                spans.append({"番号": f"{sources[0] + 1}-{sources[1] + 1}-{len(spans) + 1}",
                              "向き": vector, "範囲": (sum(start) / 2, sum(left) / 2),
                              "両側": band, "幅_mm": band[1] - band[0],
                              "線の番号": set(sources), "両側の線番号": sources, "引出線": set(),
                              "支えの記録": [n for n in (start_support, support) if n],
                              "線の端_mm": path, "通り芯の区間": interval})
            if all(b >= a - COORDINATE_EPSILON_MM for a, b in zip(start, right)):
                previous = (right, centre, support)
    return spans


def column_faces(segments, columns, *, tolerance=FACE_TOLERANCE_MM, source_numbers=None):
    """閉じた原線の四辺を探す。梁の線が横切っても柱の外周を保つ。"""
    from shapely.geometry import LineString
    from shapely.ops import unary_union

    if not columns:
        return []
    horizontal, vertical = defaultdict(list), defaultdict(list)
    numbers = range(len(segments)) if source_numbers is None else source_numbers
    for number, stroke in zip(numbers, segments):
        x, y, u, v = stroke[:4]
        if stroke[5] or (x, y) == (u, v):
            continue
        if y == v:
            horizontal[y].append((number, LineString([(x, y), (u, v)])))
        elif x == u:
            vertical[x].append((number, LineString([(x, y), (u, v)])))
    h_rails = {at: unary_union([line for _, line in lines]) for at, lines in horizontal.items()}
    v_rails = {at: unary_union([line for _, line in lines]) for at, lines in vertical.items()}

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
        hits = {}
        for dw, dd in {(width, depth), (depth, width)}:
            for x, u in extent_pairs(v_rails, px, dw):
                for y, v in extent_pairs(h_rails, py, dd):
                    sides = ((h_rails[y], horizontal[y], (x, y), (u, y)),
                             (v_rails[u], vertical[u], (u, y), (u, v)),
                             (h_rails[v], horizontal[v], (u, v), (x, v)),
                             (v_rails[x], vertical[x], (x, v), (x, y)))
                    faces = []
                    for rail, originals, a, b in sides:
                        edge = LineString([a, b])
                        if not rail.covers(edge):
                            break
                        faces.append({"辺_mm": [a, b], "原線": sorted(
                            number for number, line in originals if line.intersection(edge).length > 0
                        )})
                    if len(faces) == 4:
                        hits[(x, y, u, v)] = faces
        if len(hits) == 1:
            bounds, faces = hits.popitem()
            found.append({"番号": column["番号"], "bbox_mm": bounds,
                          "外周_mm": [face["辺_mm"][0] for face in faces],
                          "面の根拠": faces,
                          "原線": sorted({n for face in faces for n in face["原線"]})})
    return found
