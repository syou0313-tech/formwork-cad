"""支えの四角、片寄りと部材の面を、建物の座標で照合する。"""

from __future__ import annotations

import math
from collections import defaultdict

from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import linemerge, polygonize_full, unary_union
from shapely.strtree import STRtree

from . import s4_geometry as geometry

TOLERANCE_MM = geometry.FACE_TOLERANCE_MM
GRID_REACH_MM = 600.0
MIN_SIDE_MM = 1.0
COORDINATE_EPSILON_MM = geometry.COORDINATE_EPSILON_MM


def rectangle(points, *, min_side_mm=MIN_SIDE_MM):
    """塗りの輪郭・線の四角をそのまま使い、回った四角を外接箱で置き換えない。"""
    corners = list(dict.fromkeys(tuple(p) for p in points))
    if len(corners) != 4:
        return None
    polygon = Polygon(corners)
    if not polygon.is_valid or polygon.is_empty:
        return None
    ring = list(polygon.exterior.coords)[:-1]
    sides = [tuple(b[i] - a[i] for i in range(2)) for a, b in zip(ring, ring[1:] + ring[:1])]
    lengths = [math.hypot(*side) for side in sides]
    if min(lengths) < min_side_mm:
        return None
    angles = [geometry.angle(side) for side in sides]
    if any(
        abs(geometry.difference(angles[i], angles[(i + 1) % 4]) - 90) > geometry.ANGLE_TOLERANCE_DEG
        for i in range(4)
    ):
        return None
    if any(abs(lengths[i] - lengths[i + 2]) > TOLERANCE_MM for i in range(2)):
        return None
    lengths = [(lengths[i] + lengths[i + 2]) / 2 for i in range(2)]
    angle = (
        min(angles[:2])
        if math.isclose(*lengths, abs_tol=1e-5)
        else angles[lengths.index(max(lengths))]
    )
    return {
        "外周_mm": ring,
        "bbox_mm": list(polygon.bounds),
        "芯_mm": tuple(polygon.centroid.coords[0]),
        "断面_mm": sorted(lengths),
        "向き_deg": angle,
    }


def rectangles(segments, fills, *, min_side_mm=MIN_SIDE_MM, incomplete=None, local=None):
    """元から閉じた輪郭を保ち、交点と梁端の周りでは接点と重なりも解く。"""
    edges = defaultdict(list)
    for number, segment in segments:
        if segment[5]:
            continue
        ends = tuple(tuple(round(p, 4) for p in segment[i : i + 2]) for i in (0, 2))
        if ends[0] != ends[1]:
            edges[tuple(sorted(ends))].append(number)
    originals = [LineString(edge) for edge in edges]
    numbers = list(edges.values())
    tree = STRtree(originals)
    found = {}
    partials = {}

    def source_numbers(points):
        sources = set()
        for a, b in zip(points, points[1:]):
            exact = edges.get(tuple(sorted((a, b))))
            if exact:
                sources.update(exact)
            edge = LineString([a, b])
            for i in tree.query(edge, predicate="dwithin", distance=COORDINATE_EPSILON_MM):
                if all(originals[i].distance(Point(p)) <= COORDINATE_EPSILON_MM for p in (a, b)):
                    sources.update(numbers[i])
        return sorted(sources)

    def add(points, source, fill=None, *, recovered=False):
        points = list(points)
        row = rectangle(points, min_side_mm=min_side_mm)
        key = tuple(sorted(set(points)))
        if not row:
            if incomplete is None or len(key) < 2:
                return
            if fill:
                reason = "塗りの輪郭を四角と判定できない"
            elif len(key) != 4:
                reason = "閉じているが四角ではない"
            elif min(math.dist(a, b) for a, b in zip(points, points[1:])) < min_side_mm:
                reason = "最小辺に届かない"
            else:
                reason = "四角の辺か直角を確認できない"
            partial = partials.setdefault((key, reason), {"輪郭候補_mm": points, "原線": [],
                                                         "塗り": [], "理由": reason})
            entry = partial
        else:
            entry = found.setdefault(key, {**row, "原線": [], "塗り": []})
            if recovered:
                entry["接点で復元"] = True
        if fill:
            entry["塗り"].append(fill)
        else:
            entry["原線"] = sorted(set(entry["原線"]).union(source))

    def read_polygons(polygons, local_tree=None, closed=None):
        for polygon in polygons.geoms:
            if local_tree is not None and not len(local_tree.query(polygon, predicate="intersects")):
                continue
            points = list(polygon.exterior.coords)
            boundary = polygon.simplify(COORDINATE_EPSILON_MM)
            ring = list(boundary.exterior.coords)[:-1]
            corners = [p for i, p in enumerate(ring)
                       if LineString([ring[i - 1], ring[(i + 1) % len(ring)]]).distance(Point(p))
                       > COORDINATE_EPSILON_MM]
            if len(corners) >= 3:
                sources = source_numbers(points)
                key = tuple(sorted(corners))
                if closed is not None and key not in found and len(closed.query(polygon, predicate="covered_by")):
                    if incomplete is not None:
                        reason = "閉じた輪郭の内側が別の線で分かれる"
                        partials[key, reason] = {"輪郭候補_mm": points, "原線": sources,
                                                 "理由": reason, "支えの候補外": True}
                    continue
                add([*corners, corners[0]], sources, recovered=closed is not None and key not in found)

    polygons, cuts, dangles, invalid = polygonize_full(originals)
    read_polygons(polygons)
    for number, colour, points in fills:
        points = [(round(x, 4), round(y, 4)) for x, y in points]
        add(points, [], {"番号": number, "色": colour})
    if local is None:
        local_ids = range(len(originals))
    else:
        local_ids = sorted({i for area in local for i in tree.query(area, predicate="intersects")})
    if len(local_ids):
        noded = unary_union([originals[i] for i in local_ids])
        recovered, _, _, _ = polygonize_full(list(getattr(noded, "geoms", (noded,))))
        closed = STRtree([Polygon(r["外周_mm"]) for r in found.values()])
        read_polygons(recovered, STRtree(local) if local is not None else None, closed)
    if incomplete is not None:
        covered = {n for row in found.values() for n in row["原線"]}
        leftovers = [line for group in (cuts, dangles, invalid) for line in group.geoms]
        for path in _merged_paths(leftovers) if leftovers else ():
            points = list(path.coords)
            simple = list(path.simplify(COORDINATE_EPSILON_MM).coords)
            if len(simple) < 3:
                continue
            source = source_numbers(points)
            if source and not covered.issuperset(source):
                partials[(tuple(sorted(simple)), "輪郭が閉じない")] = {
                    "輪郭候補_mm": points, "原線": source, "理由": "輪郭が閉じない",
                }
    if incomplete is not None:
        incomplete.extend(partials.values())
    return sorted(found.values(), key=lambda row: (row["芯_mm"], row["断面_mm"]))


def search_area(points, reach_mm):
    x, y, u, v = geometry.box_of(points)
    return box(x - reach_mm, y - reach_mm, u + reach_mm, v + reach_mm)


def _merged_paths(lines):
    merged = linemerge(lines)
    return [merged] if merged.geom_type == "LineString" else merged.geoms


def grid_hits(shape, crossings, *, reach_mm=GRID_REACH_MM):
    """内側の交点を優先し、外側では近傍に一つある時だけ候補にする。"""
    polygon = Polygon(shape["外周_mm"])
    inside = [r for r in crossings if polygon.covers(Point(r["位置_mm"]))]
    if inside:
        return inside
    distances = [(polygon.distance(Point(r["位置_mm"])), r) for r in crossings]
    best = min((distance for distance, _ in distances), default=math.inf)
    return [
        r for distance, r in distances if best <= reach_mm and distance <= best + TOLERANCE_MM
    ]


def end_face(rails, footprint, side, tolerance=TOLERANCE_MM):
    """両方の輪郭線が端の近くで同じ支えの面に当たる時だけ、当たる2点を返す。"""
    polygon = Polygon(footprint)
    if not polygon.is_valid or polygon.is_empty:
        return None
    contacts = []
    for rail in rails:
        start, stop = rail[side], rail[1 - side]
        delta = tuple(b - a for a, b in zip(start, stop))
        length = math.hypot(*delta)
        if length <= 0:
            return None
        vector = tuple(v / length for v in delta)
        reach = lambda d: tuple(p + d * v for p, v in zip(start, vector))
        if polygon.distance(Point(start)) > tolerance:
            return None
        crossing = polygon.boundary.intersection(LineString([reach(-tolerance), tuple(stop)]))
        points = (
            [crossing] if crossing.geom_type == "Point" else list(getattr(crossing, "geoms", ()))
        )
        along = [
            (geometry.dot(tuple(p.coords[0][i] - start[i] for i in range(2)), vector), p)
            for p in points
            if p.geom_type == "Point" and not p.is_empty
        ]
        if not along:
            return None
        # 支えの表側を選ぶ。梁の中央を覆う形は端の支えとは判定しない。
        distance, point = max(along, key=lambda item: item[0])
        if distance >= length / 2:
            return None
        contacts.append(tuple(point.coords[0]))
    ring = list(polygon.exterior.coords)
    if any(
        all(edge.distance(Point(p)) <= COORDINATE_EPSILON_MM for p in contacts)
        for edge in (LineString([a, b]) for a, b in zip(ring, ring[1:]))
    ):
        return contacts
    return None


def contact_edges(outer, other):
    contact = Polygon(outer).boundary.intersection(Polygon(other))
    parts = contact.geoms if hasattr(contact, "geoms") else [contact]
    return [
        list(line.coords) for line in parts if line.geom_type == "LineString" and line.length > 0
    ]


def nearby_index(rows, *, field="外周_mm", shape_type=Polygon):
    rows = [row for row in rows if row["値"].get(field)]
    outlines = [shape_type(row["値"][field]) for row in rows]
    tree = STRtree(outlines)

    def query(shape, margin=0):
        area = shape.buffer(margin) if margin else shape
        return [rows[int(i)] for i in sorted(tree.query(area, predicate="intersects"))]

    return query
