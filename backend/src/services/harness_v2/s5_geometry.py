"""支えの四角、片寄りと部材の面を、建物の座標で照合する。"""

from __future__ import annotations

import math
from collections import defaultdict

from shapely.geometry import LineString, Point, Polygon
from shapely.ops import polygonize
from shapely.strtree import STRtree

from . import s4_geometry as geometry

TOLERANCE_MM = geometry.FACE_TOLERANCE_MM
GRID_REACH_MM = 600.0
MIN_SIDE_MM = 1.0


def rectangle(points):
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
    if min(lengths) < MIN_SIDE_MM:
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


def rectangles(segments, fills):
    """閉じた原線と塗りの両方を読み、同じ輪郭の根拠をまとめる。"""
    edges = defaultdict(list)
    for number, segment in segments:
        if segment[5]:
            continue
        ends = tuple(tuple(round(p, 4) for p in segment[i : i + 2]) for i in (0, 2))
        if ends[0] != ends[1]:
            edges[tuple(sorted(ends))].append(number)
    found = {}

    def add(points, source, colour=None):
        row = rectangle(points)
        if not row:
            return
        key = tuple(sorted(row["外周_mm"]))
        entry = found.setdefault(key, {**row, "原線": [], "塗り": []})
        if colour is None:
            entry["原線"].extend(source)
        else:
            entry["塗り"].append({"番号": source, "色": colour})

    for polygon in polygonize([LineString(edge) for edge in edges]):
        points = list(polygon.exterior.coords)
        add(points, [n for a, b in zip(points, points[1:]) for n in edges[tuple(sorted((a, b)))]])
    for number, colour, points in fills:
        add([(round(x, 4), round(y, 4)) for x, y in points], number, colour)
    return sorted(found.values(), key=lambda row: (row["芯_mm"], row["断面_mm"]))


def grid_hits(shape, crossings):
    """内側の交点を優先し、外側では近傍に一つある時だけ候補にする。"""
    polygon = Polygon(shape["外周_mm"])
    inside = [r for r in crossings if polygon.covers(Point(r["位置_mm"]))]
    if inside:
        return inside
    distances = [(polygon.distance(Point(r["位置_mm"])), r) for r in crossings]
    best = min((distance for distance, _ in distances), default=math.inf)
    return [
        r for distance, r in distances if best <= GRID_REACH_MM and distance <= best + TOLERANCE_MM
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
    return contacts


def contact_edges(outer, other):
    contact = Polygon(outer).boundary.intersection(Polygon(other))
    parts = contact.geoms if hasattr(contact, "geoms") else [contact]
    return [
        list(line.coords) for line in parts if line.geom_type == "LineString" and line.length > 0
    ]


def nearby_index(rows):
    outlines = [Polygon(row["値"]["外周_mm"]) for row in rows]
    tree = STRtree(outlines)

    def query(shape, margin=0):
        area = shape.buffer(margin) if margin else shape
        return [rows[int(i)] for i in sorted(tree.query(area, predicate="intersects"))]

    return query
