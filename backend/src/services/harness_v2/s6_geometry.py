"""部材の平面形を建物座標の実寸 mm で扱う。"""

from __future__ import annotations

import math

from shapely.geometry import LineString, Point, Polygon
from shapely.ops import linemerge, polygonize_full, unary_union
from shapely.strtree import STRtree

from . import s4_geometry as planar
from . import s5_geometry as supports

TOLERANCE_MM = supports.TOLERANCE_MM
EPSILON_MM = supports.COORDINATE_EPSILON_MM
OPENING_LIMIT_MM2 = 500_000
WALL_CONTACT_LIMIT_MM2 = 1_000_000


def ring_edges(polygon):
    ring = list(polygon.exterior.coords)
    return list(zip(ring, ring[1:]))


def polygon_of(points):
    if not points or len(points) < 3:
        return None
    polygon = Polygon(points)
    return polygon if polygon.is_valid and polygon.area > 0 else None


def parts(geometry, kind):
    if geometry.geom_type == kind:
        return [geometry] if not geometry.is_empty else []
    return [part for child in getattr(geometry, "geoms", ()) for part in parts(child, kind)]


def polygonize_edges(lines):
    lines = [line if isinstance(line, LineString) else LineString(line) for line in lines]
    if not lines:
        return [], []
    polygons, cuts, gaps, invalid = polygonize_full(unary_union(lines))
    missing = [list(line.coords) for group in (cuts, gaps, invalid) for line in parts(group, "LineString")]
    return list(polygons.geoms), missing


def outline(lines):
    regions, missing = polygonize_edges(lines)
    merged = unary_union(regions)
    # The building extent is the external contour, even with a separately measured interior opening.
    if merged.geom_type == "Polygon" and not merged.is_empty:
        return Polygon(merged.exterior), missing
    return None, [*missing, *(list(p.exterior.coords) for p in parts(merged, "Polygon"))]


def grid_perimeter(polygon, grids, *, tolerance=TOLERANCE_MM):
    """外周の曲がり角を通り芯へ独立に写し、通り間の寸法で周長を測る。"""
    if polygon is None or any(not grids.get(axis) for axis in ("X", "Y")):
        return None
    vertices = list(polygon.simplify(EPSILON_MM).exterior.coords)
    projected = []
    for point in vertices:
        position = []
        for axis, coordinate in zip(("X", "Y"), point):
            candidates = [v for v in grids[axis].values() if abs(v - coordinate) <= tolerance]
            if not candidates:
                return None
            position.append(min(candidates, key=lambda v: abs(v - coordinate)))
        projected.append(position)
    return sum(math.dist(a, b) for a, b in zip(projected, projected[1:]))


def beam_measure(rails, width_mm, written_mm, *, end_faces=None, tolerance=TOLERANCE_MM):
    if len(rails) != 2 or any(len(line) != 2 or math.dist(*line) <= EPSILON_MM for line in rails):
        return None
    a, b = rails[0]
    axis = [(q - p) / math.dist(a, b) for p, q in zip(a, b)]
    norm = planar.normal(axis)
    distances = [abs(planar.dot([v - u for u, v in zip(p, q)], norm)) for p, q in zip(*rails)]
    lines = list(zip(*end_faces)) if end_faces else rails
    length = sum(abs(planar.dot([v - u for u, v in zip(p, q)], axis)) for p, q in lines) / 2
    measured_width = sum(distances) / 2
    return {
        "幅_mm": width_mm,
        "線の幅_mm": measured_width,
        "長さ_mm": length,
        "寸法の文字_mm": written_mm,
        "幅の照合": (max(abs(width_mm - n) for n in distances) <= tolerance) if width_mm else None,
        "長さの照合": abs(length - written_mm) <= tolerance if written_mm is not None else None,
        "面の線_mm": lines,
    }


def second_rail(rail, width_mm, *, offset_side=None, grid_point=None):
    a, b = rail
    length = math.dist(a, b)
    if not width_mm or length <= EPSILON_MM:
        return None
    normal = planar.normal([(q - p) / length for p, q in zip(a, b)])
    side = offset_side
    if side not in (-1, 1):
        relative = planar.dot([g - p for g, p in zip(grid_point, a)], normal) if grid_point else 0
        side = math.copysign(1, relative) if abs(relative) > EPSILON_MM else None
    if side is None:
        return None
    return [tuple(p + side * width_mm * v for p, v in zip(point, normal)) for point in rail]


def beam_polygon(rails):
    if not rails or len(rails) != 2:
        return None
    return polygon_of([rails[0][0], rails[0][1], rails[1][1], rails[1][0]])


def end_candidates(rails, members, side, *, width_mm=None, tolerance=TOLERANCE_MM):
    """柱の幅で受けられる端を優先し、幅が足りない側では直交梁の面を探す。"""
    if not beam_polygon(rails):
        return []
    direction = [q - p for p, q in zip(*rails[0])]
    angle = planar.angle(direction)
    normal = planar.normal([n / math.hypot(*direction) for n in direction])
    results = {"柱": [], "梁": [], "基礎": []}
    for member in members:
        outer = member.get("外周_mm")
        kind = member.get("種類")
        if kind not in results or not outer:
            continue
        if kind == "梁" and (
            member.get("向き_deg") is None
            or abs(planar.difference(angle, member["向き_deg"]) - 90) > planar.ANGLE_TOLERANCE_DEG
        ):
            continue
        if kind == "柱" and width_mm is not None:
            across = [planar.dot(point, normal) for point in outer]
            if width_mm > max(across) - min(across) + EPSILON_MM:
                continue
        face = supports.end_face(rails, outer, side, tolerance=tolerance)
        if face:
            results[kind].append({
                "番号": member["番号"], "面_mm": face, "種類": kind,
                "原線からの距離_mm": sum(math.dist(p[side], q) for p, q in zip(rails, face)),
            })
    valid = results["柱"] or results["基礎"] or results["梁"]
    return sorted(valid, key=lambda c: (c["原線からの距離_mm"], c["番号"]))


def floor_regions(support_shapes, slab_edges):
    if not support_shapes and not slab_edges:
        return [], []
    occupied = unary_union(support_shapes)
    seam = [edge for member in support_shapes for edge in ring_edges(member)]
    regions, open_edges = polygonize_edges([*seam, *slab_edges])
    result = []
    for region in regions:
        result.extend(parts(region.difference(occupied), "Polygon"))
    return sorted(result, key=lambda p: p.bounds), open_edges


def crossed_regions(containers, ink):
    """四隅を結ぶ実線の囲いがある時だけ、交差する二線を開口の印として扱う。"""
    if not containers or not ink:
        return []
    lines = [LineString(line) for line in ink]
    tree = STRtree(lines)
    result = {}
    for i, first in enumerate(lines):
        for found in tree.query(first, predicate="crosses"):
            j = int(found)
            if j <= i:
                continue
            second = lines[j]
            corners = [first.coords[0], second.coords[0], first.coords[-1], second.coords[-1]]
            shape = supports.rectangle(corners)
            if not shape:
                continue
            polygon = Polygon(corners)
            if not any(container.contains(polygon) and not container.boundary.intersects(polygon)
                       for container in containers):
                continue
            edges = [lines[int(k)] for k in tree.query(polygon.boundary, predicate="intersects") if k not in (i, j)]
            if polygon.boundary.difference(unary_union(edges)).length <= EPSILON_MM:
                result[tuple(sorted(corners))] = polygon
    return list(result.values())


def contacts(polygon, members, *, exposed=False):
    """辺を重なりの端で分ける。同時に当たる相手が複数あれば両方を証拠に残す。"""
    result = []
    for side, edge in enumerate(ring_edges(polygon), 1):
        segment = LineString(edge)
        covered = []
        for number, member in members:
            for contact in parts(segment.intersection(member), "LineString"):
                a, b = sorted(segment.project(Point(p)) for p in (contact.coords[0], contact.coords[-1]))
                if b - a > EPSILON_MM:
                    covered.append((a, b, number))
        breaks = sorted({0, segment.length, *(p for a, b, _ in covered for p in (a, b))})
        for a, b in zip(breaks, breaks[1:]):
            if b - a <= EPSILON_MM:
                continue
            midpoint = (a + b) / 2
            names = sorted({n for low, high, n in covered if low <= midpoint <= high})
            result.append({
                "面": f"側面{side}", "辺": [tuple(segment.interpolate(v).coords[0]) for v in (a, b)],
                "接する物": names[0] if len(names) == 1 else "不明" if names or not exposed else "小口",
                "接続候補": names,
                "長さ_mm": b - a,
            })
    return result


def opening(area_mm2, edges, owner, *, limit_mm2=OPENING_LIMIT_MM2, faces=1):
    deducts = area_mm2 > limit_mm2
    return {
        "開口の内法の面積_mm2": area_mm2, "抜く": deducts,
        "控除する面積_mm2": area_mm2 * faces if deducts else 0,
        "辺ごとの接する物": [
            {"辺": list(edge), "面": "開口の見込み", "接する物": owner, "型枠あり": False}
            for edge in edges
        ],
    }


def wall_faces(polygon, length_mm, height_mm, columns, bottom_mm, above=None, exposed=False,
               *, bottom_contact=None, above_overlap_mm2=None, limit_mm2=WALL_CONTACT_LIMIT_MM2):
    edges = contacts(polygon, columns)
    ring = ring_edges(polygon)
    # The wall's axis is parallel to its longest sides. Only perpendicular ends can be small edges.
    longest = max(LineString(edge).length for edge in ring)
    ends = {f"側面{i}" for i, edge in enumerate(ring, 1)
            if LineString(edge).length < longest - EPSILON_MM}
    for edge in edges:
        if (edge["面"] in ends and edge["接する物"] == "不明" and not edge["接続候補"]
                and (exposed or columns)):
            edge["接する物"] = "小口"
    deductions = []
    if height_mm is not None:
        for adjacent in sorted({e["接する物"] for e in edges} - {"不明", "地盤", "小口"}):
            merged = unary_union([LineString(e["辺"]) for e in edges if e["接する物"] == adjacent])
            for point_set in parts(linemerge(merged) if merged.geom_type == "MultiLineString" else merged, "LineString"):
                area = point_set.length * height_mm
                deductions.append({"部材": adjacent, "接続面積_mm2": area, "引く": area > limit_mm2})
    if above:
        deductions.append({"部材": above, "接続面積_mm2": above_overlap_mm2,
                           "引く": above_overlap_mm2 > limit_mm2 if above_overlap_mm2 is not None else None})
    for face, partner in (("上端", above), ("下端", bottom_contact)):
        edges.extend({"面": face, "辺": list(edge), "接する物": partner or "不明"} for edge in ring_edges(polygon))
    return {
        "長さ_mm": length_mm, "高さ_mm": height_mm, "下端_mm": bottom_mm,
        "上端_mm": bottom_mm + height_mm if bottom_mm is not None and height_mm is not None else None,
        "両面の外形の面積_mm2": 2 * length_mm * height_mm if height_mm is not None else None,
        "柱・梁側の控除候補": deductions,
        "辺ごとの接する物": edges,
    }
