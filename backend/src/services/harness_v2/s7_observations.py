"""原図と部材の記録から、高さの手に渡す資料を集める。"""

from collections import defaultdict
from dataclasses import replace
import hashlib
import math
import re

from shapely.geometry import LineString, Point, box
from shapely.strtree import STRtree

from . import s1_page_roles as roles
from . import s2_grid, s2_levels as levels
from . import s3_stage as schedules
from . import s4_stage as symbols
from . import s6_geometry as geometry
from . import s7_heights as height
from . import s7_sources as sources
from . import s7_stage

SECTION_ROLES = {"断面図", "軸組図"}
FLOOR_ROLES = {"床伏図・梁伏図", "基礎伏図"}
LEVEL_TEXT = re.compile(r"(?:▽\s*)?((?:B\d+|\d+|R|PH\d*)?(?:FL|SL)|(?:設計|S)?GL|K?BM)(?:[+−±-][\d,.]+)?", re.IGNORECASE)
FLOOR_TEXT = re.compile(r"^(コンクリート天端|床コンクリート天端|仕上げ(?:面|高さ)?)[:=]?(.*)$")
STEP_TEXT = re.compile(r"^段差[:=]?([0-9][0-9,]*(?:\.[0-9]+)?)mm$", re.IGNORECASE)
FINISH_TEXT = re.compile(r"^仕上げ厚(?:さ)?[:=]?([0-9][0-9,]*(?:\.[0-9]+)?)mm$", re.IGNORECASE)
FINISH_ENTRY = re.compile(r"^([A-Z][A-Z0-9-]*[0-9][A-Z]?)[:：]?(仕上げ厚(?:さ)?[:=]?[0-9][0-9,.]*mm)$",
                          re.IGNORECASE)
TICK_Y_TOLERANCE_PT = 0.5


def _center(word):
    left, top, right, bottom = word["bbox"]
    return ((left + right) / 2, (top + bottom) / 2)


def _crop_words(raw, bounds):
    return [word for word in raw.words
            if bounds[0] <= _center(word)[0] <= bounds[2] and bounds[1] <= _center(word)[1] <= bounds[3]]


def _source(number, step, target, value, page, paper, real, refs, *, state="確定"):
    return height.make_record(number, step, target, value, state, "線と文字", ("D36",), "原図の位置と部材の記録を照合した",
                              location={"頁": page, "bbox_mm": real, "紙の上の位置": {"bbox_pt": paper}}, refs=refs)


def _figure_context(truth, base, page_result, raw_pages):
    selected = roles.foundation_inputs(page_result.get("pages", ()))["figures"]
    page_roles = {page["page"]: page for page in page_result.get("pages", ())}
    for page in base.get("頁の図") or truth.get("pages", ()):
        page_no = page["page"]
        raw = raw_pages.get(page_no)
        if raw is None or raw.error:
            continue
        info = page_roles.get(page_no, {})
        for figure in page.get("figures", ()):
            number = figure["number"]
            use = selected.get(number, {})
            role = use.get("役目")
            bounds = sources.box(figure.get("bbox_pt"))
            title = figure.get("title") or info.get("図名") or ""
            finish_source = role == "特記仕様" or (role == "詳細図" and re.search(r"仕上げ?表", title))
            if not bounds or not ((use.get("読む") and role in SECTION_ROLES | FLOOR_ROLES)
                                  or finish_source and use.get("役目の状態") == "確定"
                                  and not use.get("対象外") and not use.get("答え待ち")):
                continue
            foundation_roles = base.get("図の役目") or {}
            scoped_use = {**use, "棟": use.get("棟") or foundation_roles.get(number, {}).get("棟")}
            yield (number, "仕上げの資料" if finish_source else role, raw, bounds, scoped_use,
                   info.get("図番") or f"p{page_no}")


def _section_shapes(raw, bounds, words, beams):
    labels = []
    for word in words:
        candidates = [piece for piece in symbols.read_word(word, {}) if piece["符号"] in beams]
        if len(candidates) == 1:
            labels.append((word, candidates[0]["符号"]))
    if not labels:
        return []
    lines = [(s[:2], s[2:4]) for s in raw.segments if not s[5] and
             all(bounds[0] <= p[0] <= bounds[2] and bounds[1] <= p[1] <= bounds[3] for p in (s[:2], s[2:4]))]
    regions, _ = geometry.polygonize_edges(lines)
    tree = STRtree(regions)
    tagged = defaultdict(list)
    for word, code in labels:
        found = tree.query(Point(_center(word)), predicate="within")
        if len(found) == 1:
            tagged[int(found[0])].append((word, code))
    return [(regions[i], entries[0]) for i, entries in tagged.items() if len(entries) == 1]


def _section_grid_names(polygon, words, raw):
    left, _, right, _ = polygon.bounds
    names = []
    for word in words:
        text = roles.norm(word["text"])
        if not s2_grid.parse_name(text):
            continue
        x, _ = _center(word)
        tolerance = max(word["bbox"][2] - word["bbox"][0], TICK_Y_TOLERANCE_PT)
        if min(abs(x - left), abs(x - right)) <= tolerance and any(
            abs(stroke[0] - stroke[2]) <= TICK_Y_TOLERANCE_PT and abs(stroke[0] - x) <= tolerance
            and LineString((stroke[:2], stroke[2:4])).distance(polygon) <= tolerance
            for stroke in raw.segments
        ):
            names.append(text)
    return set(names)


def _beam_sources(raw, bounds, words, use, page, figure, source_ref, by_code):
    floors = {levels.floor_identifier(entry.get("床の階")) for entry in use["階の対応"]} - {None}
    building = use.get("棟")
    rectangles = _section_shapes(raw, bounds, words, by_code)
    if not rectangles:
        return []
    marks = []
    strokes = [s for s in raw.segments if s[:2] != s[2:4]]
    tree = STRtree([LineString((s[:2], s[2:4])) for s in strokes])
    for word in words:
        literal = word["text"].strip()
        if LEVEL_TEXT.fullmatch(literal):
            x0, y0, x1, y1 = word["bbox"]
            size = max(y1 - y0, 0.5)
            nearby = [strokes[i] for i in tree.query(box(x0 - size, y0 - size, x1 + size, y1 + size))]
            apex = levels.level_apex(replace(raw, segments=nearby), word["bbox"])
            if apex:
                end_points = [apex]
                for i in tree.query(Point(apex).buffer(TICK_Y_TOLERANCE_PT)):
                    stroke = strokes[i]
                    for start, end in ((stroke[:2], stroke[2:4]), (stroke[2:4], stroke[:2])):
                        if math.dist(start, apex) <= TICK_Y_TOLERANCE_PT and levels._horizontal(stroke):
                            end_points.append(end)
                marks.append((word, apex, tuple(dict.fromkeys(end_points))))
    result = []
    for rectangle_index, (polygon, (word, code)) in enumerate(rectangles):
        left, top, right, bottom = polygon.bounds
        applicable = [beam for beam in by_code[code] if (
            sources.scope(beam)[1] in floors and (sources.scope(beam)[0] == (building or levels.WHOLE))
        )]
        if len(applicable) > 1:
            grids = _section_grid_names(polygon, words, raw)
            applicable = [beam for beam in applicable if any(len(common) == 2 and set(common) <= grids
                          for common in (height.fields(beam).get("通り芯の区間") or {}).values())]
        if len(applicable) != 1:
            continue
        (beam,) = applicable
        attached, candidates = {}, []
        for field, y in (("天端", top), ("下端", bottom)):
            labels = []
            for item, apex, end_points in marks:
                if abs(apex[1] - y) > TICK_Y_TOLERANCE_PT:
                    continue
                faces = {(i, j) for i, (other, _) in enumerate(rectangles)
                         for j in (1, 3) for x, edge_y in end_points
                         if other.bounds[0] <= x <= other.bounds[2]
                         and abs(edge_y - other.bounds[j]) <= TICK_Y_TOLERANCE_PT}
                point = {"原文": item["text"], "頂点_紙pt": list(apex),
                         "印と引出線の端_紙pt": [list(p) for p in end_points],
                         "文字の範囲_紙pt": item["bbox"]}
                if faces == {(rectangle_index, 1 if field == "天端" else 3)}:
                    labels.append((item, point))
                elif left <= _center(item)[0] <= right:
                    candidates.append({**point, "理由": "頂点と引出線から対象面を一つに絞れない"})
            if len(labels) == 1:
                attached[field] = labels[0]
            if len(labels) > 1:
                candidates.extend({**point, "理由": "同じ面に高さの印が複数ある"} for _, point in labels)
        v = {**height.scope_values(beam), "部材": beam["番号"], "資料の図": figure, "頁番号": raw.page,
             "符号の範囲_紙pt": word["bbox"], "対象_紙pt": list(polygon.bounds), "範囲_紙pt": list(bounds),
             **{name: mark["text"] for name, (mark, _) in attached.items()},
             "高さの記号の範囲_紙pt": {name: mark["bbox"] for name, (mark, _) in attached.items()},
             "採用した高さ記号": {name: point for name, (_, point) in attached.items()},
             "高さ記号の候補": candidates}
        real = (beam.get("根拠の位置") or {}).get("bbox_mm")
        if real is None and height.fields(beam).get("外周_mm"):
            real = geometry.planar.box_of(height.fields(beam)["外周_mm"])
        token = hashlib.sha256(repr((tuple(word["bbox"]), tuple(polygon.bounds))).encode()).hexdigest()[:16]
        result.append(_source(f"S7-source-{figure}-{beam['番号']}-{token}", "7-1", "断面図で梁を示す資料",
                              v, page, list(polygon.bounds), real,
                              [source_ref, use["記録番号"], beam["番号"]]))
    return result


def _floor_sources(words, use, page, figure, source_ref, placement, zones, base):
    if not placement or not zones:
        return [], [], {}
    regions = [(zone, polygon) for zone in zones
               if (polygon := geometry.polygon_of(height.fields(zone).get("外周_mm"))) is not None]
    if not regions:
        return [], [], {}
    tree = STRtree([polygon for _, polygon in regions])
    result, finishes, slope_zones = [], [], {}
    transform = symbols._building_coordinates(placement)[0]
    indexed = {r["番号"]: r for r in base.get("records", ())}
    datums = {building: sources.level_records(building, book, indexed)
              for building, book in base.get("高さ", {}).items()}
    for index, word in enumerate(words):
        text = levels.norm(word["text"])
        finish = FINISH_TEXT.fullmatch(text)
        observed = None if finish else FLOOR_TEXT.fullmatch(text)
        slope = text.startswith("水勾配") or text.startswith("排水勾配")
        if not (observed or finish or slope):
            continue
        hits = tree.query(Point(transform(_center(word))), predicate="within")
        if len(hits) != 1:
            continue
        zone, polygon = regions[hits[0]]
        v = {**height.scope_values(zone), "区画": zone["番号"], "原文": word["text"]}
        refs = [source_ref, use["記録番号"], zone["番号"]]
        if slope:
            v["勾配"] = True
            slope_record = _source(f"S7-source-{figure}-slope-{index}", "7-4", "区画の水勾配",
                                   v, page, word["bbox"], list(polygon.bounds), refs)
            slope_zones[zone["番号"]] = slope_record
            continue
        if observed:
            building, floor = sources.scope(zone)
            absolute, datum, reason = height._height(observed[2], datums.get(building, {}), floor, None)
            if reason:
                continue
            v.update({height.ABSOLUTE: absolute, "高さの種類": "仕上げ" if observed[1].startswith("仕上げ") else "コンクリート天端"})
            refs.append(datum["番号"])
        else:
            v["仕上げの厚さ_mm"] = float(finish[1].replace(",", ""))
        record = _source(f"S7-source-{figure}-floor-{index}", "7-4",
                         "区画の床の高さ" if observed else "区画の仕上げ厚さ", v, page,
                         word["bbox"], list(polygon.bounds), refs)
        (result if observed else finishes).append(record)
    return result, finishes, slope_zones


def _outline_key(row):
    return (*sources.scope(row), height.fields(row).get("図"))


def _outside_edge(row, points, outlines):
    witnesses = outlines.get(_outline_key(row), ())
    if len(witnesses) != 1 or not s7_stage._edge_key(row, points):
        return None
    border, number = witnesses[0]
    return number if border.covers(LineString(points)) else None


def _beam_edges(zones, beams, *, include_partial=False, outlines=None):
    """梁の対向する二側面で床の重なる長手区間を測る。"""
    per_beam = defaultdict(list)
    for zone in zones:
        for edge in zone.get("辺ごとの接する物", ()):
            if edge.get("辺") and edge.get("接する物") in beams:
                per_beam[edge["接する物"]].append((zone, LineString(edge["辺"])))
    result = []
    for number, sides in per_beam.items():
        beam = beams[number]
        bv = height.fields(beam)
        rails = bv.get("面の線_mm") or bv.get("線の端_mm")
        if not rails or len(rails) != 2 or beam["状態"] not in ("確定", "仮"):
            continue
        left, right = map(LineString, rails)
        a, b = left.coords[0], left.coords[-1]
        length = math.dist(a, b)
        if length <= geometry.EPSILON_MM:
            continue
        axis = tuple((v - u) / length for u, v in zip(a, b))
        normal = geometry.planar.normal(axis)
        center = (geometry.planar.dot(a, normal) + geometry.planar.dot(right.coords[0], normal)) / 2
        opposite = [[], []]
        for zone, edge in sides:
            if zone["状態"] not in ("確定", "仮") or sources.scope(beam) != sources.scope(zone) or bv.get("図") != height.fields(zone).get("図"):
                continue
            on = [i for i, rail in enumerate((left, right)) if rail.distance(Point(edge.coords[0])) <= geometry.EPSILON_MM
                  and rail.distance(Point(edge.coords[-1])) <= geometry.EPSILON_MM]
            if len(on) == 1:
                low, high = sorted(geometry.planar.dot(p, axis) for p in (edge.coords[0], edge.coords[-1]))
                offset = geometry.planar.dot(edge.coords[0], normal)
                opposite[on[0]].append((low, high, offset, zone))
        stops = sorted({end for side in opposite for start, stop, _, _ in side for end in (start, stop)})
        for start, end in zip(stops, stops[1:]):
            mid = (start + end) / 2
            matches = [[(offset, zone) for low, high, offset, zone in side if low <= mid <= high] for side in opposite]
            if end - start <= geometry.EPSILON_MM:
                continue
            if include_partial and sorted(map(len, matches)) == [0, 1]:
                side = 0 if matches[0] else 1
                offset, zone = matches[side][0]
                points = [[distance * x + offset * y for x, y in zip(axis, normal)] for distance in (start, end)]
                zone_id = zone["番号"]
                opposite_offset = geometry.planar.dot((left, right)[1 - side].coords[0], normal)
                opposite_points = [[distance * x + opposite_offset * y for x, y in zip(axis, normal)]
                                   for distance in (start, end)]
                outline = _outside_edge(beam, opposite_points, outlines or {})
                value = {**height.scope_values(beam), "辺": points, "接する物": number, "両側の区画": [zone_id],
                         "梁の面ごとの床区画": [zone_id if i == side else None for i in range(2)],
                         "区画側の辺_mm": {zone_id: points}}
                if outline:
                    value.update({"片側だけに床がある": True, "外形の記録": outline})
                else:
                    value["未確認の側"] = 1 - side
                location = beam.get("根拠の位置") or {}
                result.append(_source(f"S7-source-floor-edge-{number}-{len(result) + 1}", "7-4", "梁の片側で確認した床区画の辺",
                                      value, location.get("頁"), sources.paper(beam), geometry.planar.box_of(points),
                                      [number, zone_id, *([outline] if outline else [])],
                                      state="確定" if outline and height.confirmed([beam, zone]) else "仮"))
                continue
            if not all(len(hits) == 1 for hits in matches):
                continue
            (l_offset, l_zone), (r_offset, r_zone) = (hits[0] for hits in matches)
            if l_zone["番号"] == r_zone["番号"]:
                continue
            def endpoints(offset):
                return [[distance * x + offset * y for x, y in zip(axis, normal)] for distance in (start, end)]
            points = endpoints(center)
            ids = [l_zone["番号"], r_zone["番号"]]
            value = {**height.scope_values(beam), "辺": points, "接する物": number, "両側の区画": ids,
                     "区画側の辺_mm": {ids[0]: endpoints(l_offset), ids[1]: endpoints(r_offset)}}
            location = beam.get("根拠の位置") or {}
            state = "確定" if height.confirmed([beam, l_zone, r_zone]) else "仮"
            result.append(_source(f"S7-source-floor-edge-{number}-{len(result) + 1}", "7-4", "梁を挟む床区画の辺",
                                  value, location.get("頁"), sources.paper(beam),
                                  geometry.planar.box_of(points), [number, *ids], state=state))
    return result


def _step_details(raw, bounds, words, use, page, figure, source_ref, zones, edges):
    floors = {levels.floor_identifier(entry.get("床の階")) for entry in use["階の対応"]} - {None}
    building = use.get("棟") or levels.WHOLE
    by_symbol = defaultdict(list)
    for row in zones.values():
        owner, floor = sources.scope(row)
        if owner == building and floor in floors and (code := height.fields(row).get("符号")):
            by_symbol[code].append(row["番号"])
    tagged = _section_shapes(raw, bounds, words, by_symbol)
    by_zone = defaultdict(list)
    for polygon, (label, code) in tagged:
        if len(by_symbol[code]) == 1:
            by_zone[by_symbol[code][0]].append((polygon, label))
    job_steps = [(word, size) for word in words
                 if (token := levels.norm(word["text"])).startswith("段差")
                 and ((size := STEP_TEXT.fullmatch(token)) or token == "段差")]
    result, links = [], {}
    for edge in edges:
        v = height.fields(edge)
        ids = v.get("両側の区画") or ()
        if len(ids) != 2 or not all(len(by_zone[n]) == 1 for n in ids):
            continue
        sides = [by_zone[n][0] for n in ids]
        a, b = sorted((shape for shape, _ in sides), key=lambda shape: shape.bounds[0])
        if a.intersects(b) or a.bounds[2] > b.bounds[0]:
            continue
        span = (a.bounds[2], b.bounds[0])
        low, high = min(a.bounds[1], b.bounds[1]), max(a.bounds[3], b.bounds[3])
        text = [(word, match) for word, match in job_steps
                if span[0] <= _center(word)[0] <= span[1]
                and low - 2 * (word["bbox"][3] - word["bbox"][1]) <= _center(word)[1] <= high]
        targets = {n: list(shape.bounds) for n, (shape, _) in zip(ids, sides)}
        value = {"辺の記録": edge["番号"], "頁番号": raw.page, "範囲_紙pt": list(bounds),
                 "両側の対象_紙pt": targets, "両側の区画": list(ids),
                 "符号の位置_紙pt": {n: label["bbox"] for n, (_, label) in zip(ids, sides)}}
        readings = {}
        for number, (polygon, _) in zip(ids, sides):
            marks = [(word, match) for word in words if polygon.covers(Point(_center(word)))
                     and (match := FLOOR_TEXT.fullmatch(levels.norm(word["text"]))) and match[2]]
            if len(marks) == 1:
                word, match = marks[0]
                readings[number] = {"原文": word["text"], "bbox_紙pt": word["bbox"],
                                    "高さの文字": match[2],
                                    "種類": "仕上げ" if match[1].startswith("仕上げ") else "コンクリート天端"}
        value["両側の高さの根拠"] = readings
        if len(readings) == 2 and all(item["種類"] == "コンクリート天端" for item in readings.values()):
            value["両側の高さの種類"] = "コンクリート天端"
        else:
            value["高さの種類が決まらない理由"] = "両側のコンクリート天端の原文を一つずつ確かめられない"
        value["段差の記号あり"] = len(text) == 1
        if len(text) == 1:
            word, match = text[0]
            value.update({"原文": word["text"], "原文の範囲_紙pt": word["bbox"]})
            if match:
                value["段差_mm"] = float(match[1].replace(",", ""))
        crop = geometry.planar.box_of([p for target in targets.values() for p in geometry.planar.corners(target)])
        record = _source(f"S7-source-{figure}-step-{edge['番号']}", "7-4", "断面図にある床の段差の資料",
                         value, page, crop, geometry.planar.box_of(v["辺"]) if v.get("辺") else None,
                         [source_ref, use["記録番号"], edge["番号"], *ids])
        result.append(record)
        links[edge["番号"]] = record["番号"]
    return result, links


def _scoped_floor_symbols(use, zones):
    floors = {levels.floor_identifier(entry.get("床の階")) for entry in use["階の対応"]} - {None}
    by_symbol = defaultdict(list)
    for row in zones:
        building, floor = sources.scope(row)
        if building == (use.get("棟") or levels.WHOLE) and floor in floors and (code := height.fields(row).get("符号")):
            by_symbol[code].append(row)
    return by_symbol


def _section_finishes(raw, bounds, words, use, page, figure, source_ref, zones):
    by_symbol = _scoped_floor_symbols(use, zones)
    result = []
    for polygon, (_, code) in _section_shapes(raw, bounds, words, by_symbol):
        if len(by_symbol[code]) != 1:
            continue
        zone, = by_symbol[code]
        for i, word in enumerate(words):
            match = FINISH_TEXT.fullmatch(levels.norm(word["text"]))
            if match and polygon.covers(Point(_center(word))):
                value = {**height.scope_values(zone), "区画": zone["番号"], "原文": word["text"],
                         "仕上げの厚さ_mm": float(match[1].replace(",", ""))}
                result.append(_source(f"S7-source-{figure}-finish-{i}", "7-4", "断面図の区画の仕上げ厚さ",
                                      value, page, word["bbox"], height.fields(zone).get("bbox_mm"),
                                      [source_ref, use["記録番号"], zone["番号"]]))
    return result


def _written_finishes(words, use, page, figure, source_ref, zones):
    by_symbol = _scoped_floor_symbols(use, zones)
    result = []
    for i, word in enumerate(words):
        match = FINISH_ENTRY.fullmatch(levels.norm(word["text"]))
        if not match or len(by_symbol[match[1]]) != 1:
            continue
        zone, = by_symbol[match[1]]
        thickness = FINISH_TEXT.fullmatch(match[2])
        if thickness:
            value = {**height.scope_values(zone), "区画": zone["番号"], "原文": word["text"],
                     "仕上げの厚さ_mm": float(thickness[1].replace(",", ""))}
            result.append(_source(f"S7-source-{figure}-finish-note-{i}", "7-4", "特記や表の仕上げ厚さ",
                                  value, page, word["bbox"], height.fields(zone).get("bbox_mm"),
                                  [source_ref, use["記録番号"], zone["番号"]]))
    return result


def _plan_steps(words, placement, edges, figure, page, source_ref):
    if not placement:
        return []
    transform = symbols._building_coordinates(placement)[0]
    located = [(edge, LineString(height.fields(edge)["辺"])) for edge in edges
               if height.fields(edge).get("図") == figure and height.fields(edge).get("辺")]
    index = STRtree([line for _, line in located])
    result = []
    for i, word in enumerate(words):
        token = levels.norm(word["text"])
        match = STEP_TEXT.fullmatch(token)
        if token != "段差" and not match:
            continue
        shape = box(*geometry.planar.box_of([transform(p) for p in geometry.planar.corners(word["bbox"])]))
        hits = index.query(shape, predicate="intersects")
        if len(hits) == 1:
            edge, line = located[hits[0]]
            value = {"辺の記録": edge["番号"], "段差の記号あり": True, "原文": word["text"]}
            if match:
                value["段差_mm"] = float(match[1].replace(",", ""))
            result.append(_source(f"S7-source-{figure}-plan-step-{i}", "7-4", "伏図の床の段差の資料",
                                  value, page, word["bbox"], list(line.bounds), [source_ref, edge["番号"]]))
    return result


def connect(truth, base, pages, shapes, raw_pages):
    beams = shapes.get("梁", ())
    outlines = defaultdict(list)
    for record in shapes.get("records", ()):
        if record.get("対象") == "建物の外形" and record.get("状態") == "確定":
            polygon = geometry.polygon_of(height.fields(record).get("外周_mm"))
            if polygon is not None:
                outlines[_outline_key(record)].append((polygon.exterior, record["番号"]))
    zones = []
    for zone in shapes.get("床", ()):
        edges = []
        for edge in zone.get("辺ごとの接する物", ()):
            outline = (_outside_edge(zone, edge.get("辺"), outlines)
                       if edge.get("接する物") == "小口" else None)
            edges.append({**edge, "床の外縁": True, "外形の記録": outline} if outline else edge)
        zones.append({**zone, "辺ごとの接する物": edges} if edges else zone)
    by_code, by_figure = defaultdict(list), defaultdict(list)
    for beam in beams:
        if code := height.fields(beam).get("符号"):
            by_code[code].append(beam)
    for zone in zones:
        if figure := height.fields(zone).get("図"):
            by_figure[figure].append(zone)
    marks, cuts, readings, finishes, slopes, steps = [], [], [], [], {}, []
    beam_edges = _beam_edges(zones, {beam["番号"]: beam for beam in beams}, include_partial=True, outlines=outlines)
    explicit = [*shapes.get("床の辺", ()), *beam_edges]
    shared = [edge for edge in s7_stage._floor_edges(zones, list(explicit))
              if len(set(height.fields(edge).get("両側の区画") or ())) == 2]
    zone_index = {r["番号"]: r for r in zones}
    step_links = defaultdict(list)
    plan_links = defaultdict(list)
    placements = (base.get("図の土台") or {}).get("渡す図", {})
    for figure, role, raw, box, use, page in _figure_context(truth, base, pages, raw_pages):
        words = _crop_words(raw, box)
        source_ref = f"S0-{truth['source_sha256'][:12]}-p{raw.page}-raw"
        if role in SECTION_ROLES:
            finishes.extend(_section_finishes(raw, box, words, use, page, figure, source_ref, zones))
            for evidence in _beam_sources(raw, box, words, use, page, figure, source_ref, by_code):
                cuts.append(evidence)
                if "天端" in evidence["値"] or "下端" in evidence["値"]:
                    marks.append(evidence)
            if shared:
                found, links = _step_details(raw, box, words, use, page, figure, source_ref, zone_index, shared)
                steps.extend(found)
                for edge, record in links.items():
                    step_links[edge].append(record)
        elif role == "仕上げの資料":
            finishes.extend(_written_finishes(words, use, page, figure, source_ref, zones))
        elif role in FLOOR_ROLES and figure in by_figure:
            more_readings, more_finishes, more_slopes = _floor_sources(
                words, use, page, figure, source_ref, placements.get(figure), by_figure[figure], base)
            readings.extend(more_readings)
            finishes.extend(more_finishes)
            slopes.update(more_slopes)
            for record in _plan_steps(words, placements.get(figure), shared, figure, page, source_ref):
                steps.append(record)
                plan_links[record["値"]["辺の記録"]].append(record["番号"])
    all_edges = {r["番号"]: r for r in (*explicit, *(r for r in shared if r["番号"] in step_links or r["番号"] in plan_links))}
    step_index = {r["番号"]: r for r in steps}
    for number in sorted(step_links.keys() | plan_links.keys()):
        candidates = step_links[number]
        roots = [*candidates, *plan_links[number]]
        edge = all_edges[number]
        alternatives = [height.fields(step_index[n]) for n in roots]
        dimensions = {v["段差_mm"] for v in alternatives if "段差_mm" in v}
        value = {**height.fields(edge), "高さ断面の候補": candidates}
        if len(candidates) == 1:
            value["高さ断面の記録"] = candidates[0]
        if any(v.get("段差の記号あり") for v in alternatives):
            value["段差の記号あり"] = True
        if len(dimensions) == 1:
            value["段差の記録"] = next(n for n in roots if "段差_mm" in height.fields(step_index[n]))
        if len(dimensions) > 1:
            value["辺の食い違い"] = {**value.get("辺の食い違い", {}), "断面の段差_mm": sorted(dimensions)}
        all_edges[number] = {**edge, "値": value, "頼った値": [*edge.get("頼った値", ()), *roots]}
    for number, slope in slopes.items():
        slope["頼った値"] = [n for n in slope["頼った値"] if n != number]
    local_zones = [{**zone, "値": {**height.fields(zone), "勾配": True},
                    "頼った値": [*zone.get("頼った値", ()), slopes[zone["番号"]]["番号"]]}
                   if zone["番号"] in slopes else zone for zone in zones]
    originally_explicit = {r["番号"] for r in shapes.get("床の辺", ())}
    observed_edges = [row for number, row in all_edges.items() if number not in originally_explicit]
    evidence = {row["番号"]: row for row in (*cuts, *readings, *finishes, *observed_edges, *slopes.values(), *steps)}
    return {
        **shapes, "床": local_zones, "高さの記号": [*shapes.get("高さの記号", ()), *marks],
        "高さの断面": [*shapes.get("高さの断面", ()), *cuts],
        "区画の高さ": [*shapes.get("区画の高さ", ()), *readings],
        "床の仕上げ": [*shapes.get("床の仕上げ", ()), *finishes],
        "床の辺": list(all_edges.values()),
    }, list(evidence.values())
