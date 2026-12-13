"""第4段で残った梁の札を、第5段で初めて読めた支えの面で照合する。"""
from collections import defaultdict
from math import dist

from shapely.geometry import LineString, Point, Polygon

from . import s4_geometry as planar
from . import s4_stage as symbols
from . import s5_geometry as geometry


def _claimed_spans(rows):
    claimed = []
    for row in rows:
        v = row["値"]
        rails = v.get("線の端_mm")
        if not rails or len(rails) != 2:
            continue
        delta = tuple(b-a for a, b in zip(*rails[0]))
        if dist(*rails[0]) > 0:
            claimed.append((planar.angle(delta), rails, set(v.get("線の対") or ())))
    return claimed


def _is_claimed(claimed, direction, band, rails, numbers):
    normal = planar.normal(direction)
    low, high = sorted(planar.dot(p, direction) for p in rails[0])
    for angle, prior, prior_numbers in claimed:
        if planar.difference(planar.angle(direction), angle) > planar.ANGLE_TOLERANCE_DEG:
            continue
        a, b = sorted(planar.dot(p, direction) for p in prior[0])
        if min(b, high) - max(a, low) <= planar.COORDINATE_EPSILON_MM:
            continue
        sides = [planar.dot(line[0], normal) for line in prior]
        if prior_numbers.intersection(numbers) or any(abs(x-y) <= geometry.TOLERANCE_MM for x in sides for y in band):
            return True
    return False


def _nested_footings(supports):
    by_grid = defaultdict(list)
    for row in supports:
        value = row["値"]
        if value.get("通り") and value.get("外周_mm") and row["状態"] == "確定":
            by_grid[tuple(sorted(value["通り"].items()))].append(row)
    result = defaultdict(set)
    for rows in by_grid.values():
        for footing in (r for r in rows if r["値"]["種類"] == "独立基礎"):
            outer = Polygon(footing["値"]["外周_mm"])
            for pad in (r for r in rows if r["値"]["種類"] == "基礎の上の台"
                        and r["値"].get("積算の種類") in (None, "柱", "基礎柱")):
                if outer.covers(Polygon(pad["値"]["外周_mm"])):
                    result[pad["番号"]].add(footing["番号"])
    return result


def _open_intervals(direction, band, limits, shapes, nested):
    # 第4段の柱面と同じ方法で、二本線の共通部分を外周の面で区切る。
    start = (max(a for a, _ in limits),) * 2
    stop = (min(b for _, b in limits),) * 2
    cuts = planar._cuts(direction, band, limits, shapes)
    # 台面に実際の二本線が届いた時だけ、台を包む独立基礎の外面で先に切るのを避ける。
    behind = {footing for _, _, _, support in cuts for footing in nested.get(support, ())}
    for left, right, _, support in cuts:
        if support in behind:
            continue
        if max(start) < min(left):
            yield start, left
        if all(b >= a for a, b in zip(start, right)):
            start = right
    if max(start) < min(stop):
        yield start, stop


def grid_pedestals(rows):
    by_grid = defaultdict(list)
    for row in rows:
        value = row["値"]
        if value.get("種類") == "基礎の上の台" and value.get("通り") and value.get("探索結果"):
            by_grid[tuple(sorted(value["通り"].items()))].append(row)
    return by_grid


def pending_pedestals(hits, grid, rails):
    """同じ交点で支持先が変わり得る台を拾う。投影しただけの面は内法にしない（確定した基礎柱は default_pad_face で既定の仮の値を出す）。"""
    pending = {}
    a, b = rails[0]
    length = dist(a, b)
    if not length:
        return []
    normal = planar.normal(tuple((y-x)/length for x, y in zip(a, b)))
    band = [planar.dot(rail[0], normal) for rail in rails]
    for row, _ in hits:
        value = row["値"]
        if value.get("種類") == "基礎の上の台" and value.get("積算の種類の問い") and not value.get("積算の種類"):
            pending[row["番号"]] = row
        if value.get("種類") != "独立基礎" or not value.get("通り"):
            continue
        for pad in grid.get(tuple(sorted(value["通り"].items())), ()):
            ring = pad["値"].get("外周_mm")
            if ring:
                if not Polygon(value["外周_mm"]).covers(Polygon(ring)):
                    continue
                across = [planar.dot(p, normal) for p in ring]
                if min(band) < min(across) - geometry.TOLERANCE_MM or max(band) > max(across) + geometry.TOLERANCE_MM:
                    continue
            pending[pad["番号"]] = pad
    return list(pending.values())


def default_pad_face(pads, hits, rails, side):
    """既定（基礎梁は基礎柱の面から面まで）で採る台の面。決められない時は None。

    台が一つだけ・位置が確定・基礎柱と答え済み・外周がある・梁の線が独立基礎の面で止まっていて
    台は同じ端の当たりに入っていない時だけ、梁の二本の線を台の梁側の面まで延ばした二点を返す。
    """
    if len(pads) != 1 or len(hits) != 1:
        return None
    pad = pads[0]
    value = pad["値"]
    if (pad["状態"] != "確定" or value.get("積算の種類") != "基礎柱" or not value.get("外周_mm")
            or pad["番号"] == hits[0][0]["番号"]):
        return None
    polygon = Polygon(value["外周_mm"])
    if not polygon.is_valid or polygon.is_empty:
        return None
    contacts = []
    for rail in rails:
        start, stop = rail[side], rail[1 - side]
        length = dist(start, stop)
        if not length:
            return None
        vector = tuple((b - a) / length for a, b in zip(start, stop))
        reach = max(length, polygon.bounds[2] - polygon.bounds[0] + polygon.bounds[3] - polygon.bounds[1])
        line = LineString([tuple(p - reach * v for p, v in zip(start, vector)), tuple(stop)])
        crossing = polygon.boundary.intersection(line)
        parts = [crossing] if crossing.geom_type != "GeometryCollection" and not hasattr(crossing, "geoms") \
            else list(crossing.geoms)
        # 梁の線が台の辺に重なる時は、線分の両端も面の候補にする。
        points = [Point(c) for part in parts if not part.is_empty for c in part.coords]
        along = [(planar.dot(tuple(p.coords[0][i] - start[i] for i in range(2)), vector), p) for p in points]
        # 梁の内側に最も近い台の面（梁の中央より手前）を採る。
        near = [item for item in along if item[0] < length / 2]
        if not near:
            return None
        contacts.append(tuple(max(near, key=lambda item: item[0])[1].coords[0]))
    ring = list(polygon.exterior.coords)
    if any(all(LineString([a, b]).distance(Point(p)) <= geometry.COORDINATE_EPSILON_MM for p in contacts)
           for a, b in zip(ring, ring[1:])):
        return pad, contacts
    return None


def _supported_pair(rails, index, tagged, source_strokes):
    from . import s5_stage as stage

    ends = stage._fit_faces({"値": {"線の端_mm": rails}}, index)
    if not all(len(side) == 1 and side[0][0]["状態"] == "確定" for side in ends):
        return None
    ids = tuple(side[0][0]["番号"] for side in ends)
    if ids[0] == ids[1] or not tagged.intersection(ids):
        return None
    # 平行とみなした角度に射影した二本線と実際の原線は、両端の面でも重なる必要がある。
    for i, stroke in enumerate(source_strokes):
        line = LineString((stroke[:2], stroke[2:4]))
        if any(line.distance(Point(side[0][1][i])) > geometry.TOLERANCE_MM for side in ends):
            return None
    return ids


def _near_band(value, normal, band, edge):
    """札が二本線の帯から探索半径以内にあるか。edge なら文字の枠の縁から測る。"""
    box = value.get("bbox_mm") if edge else None
    points = ([(box[0], box[1]), (box[2], box[1]), (box[2], box[3]), (box[0], box[3])]
              if box and len(box) == 4 else [value["位置_mm"]])
    across = [planar.dot(p, normal) for p in points]
    return min(across) <= band[1] + symbols.PICK_RADIUS_MM and max(across) >= band[0] - symbols.PICK_RADIUS_MM


def unverified_tag_rows(beams, symbol_rows):
    """第4段で同じ線の候補にまとめた札も、位置と断面を一枚ずつ支えに照合する。"""
    by_number = {r["番号"]: r for r in symbol_rows}
    owners = defaultdict(set)
    found = {}
    for beam in beams:
        v = beam["値"]
        primary = v.get("符号の札")
        if not primary:
            continue
        numbers = [primary]
        if v.get("決めた道") == "符号の札" and v.get("同定した線の対"):
            numbers = list(dict.fromkeys([primary, *v.get("候補の札", ())]))
        for number in numbers:
            owners[number].add(beam["番号"])
        if (beam["状態"] in ("確定", "手拾い") or beam.get("出どころ") == "人" or v.get("決めた道") == "人"
                or v.get("線の照合済み") or v.get("通り芯の区間") or v.get("線の端_mm")):
            continue
        tags = [by_number.get(n) for n in numbers]
        if any(not t or t["値"].get("符号") != v.get("符号") or any(
                t["値"].get(k) != v.get(k) for k in ("棟", "図", "床の階")) for t in tags):
            continue
        # 同定した対そのものは内法の根拠にしない。
        found[beam["番号"]] = [{**t, "値": {k: x for k, x in t["値"].items() if k != "同定した線の対"}}
                             for t in tags]
    return {number: tags for number, tags in found.items() if all(len(owners[t["番号"]]) == 1 for t in tags)}


def matched_sources(beam, tags, resolved):
    """別々の区間が一意に照合できた時だけ仮スパンを置き換え、同じ範囲は二重に拾わない。"""
    if not tags:
        return [resolved.get(beam["番号"], beam)]
    matches = [resolved.get(tag["番号"]) for tag in tags]
    if not all(matches):
        return [beam]
    if len(matches) == 1:
        return matches
    regions = []
    for row in matches:
        a, b = row["値"]["線の端_mm"]
        region = Polygon([a[0], a[1], b[1], b[0]])
        if not region.is_valid or region.is_empty or any(region.intersection(other).area > 0 for other in regions):
            return [beam]
        regions.append(region)
    result = []
    for row in matches:
        value = {**row["値"], "第4段の仮スパン": beam["番号"]}
        if order := beam["値"].get("区分の配置待ち"):
            value["区分の配置待ち"] = order
        if value.get("区分の配置待ち"):
            row = {**row, "状態": "仮", "問いの番号": value.get("第4段の確認待ち") or beam.get("問いの番号")}
        result.append({**row, "値": value})
    return result


def supported_marks(job, beams, supports, sections, reserved=(), tags=()):
    """断面・方向・符号位置と両端がそろう一組だけ。競合する札は保留する。"""
    if not any(r["値"].get("四辺の原線") for r in supports):
        return {}
    sections = {r["番号"]: r for r in sections if r["状態"] == "確定"}
    marks = []
    present = {b["番号"] for b in beams}
    for row in [*beams, *(t for t in tags if t["番号"] not in present)]:
        v = row["値"]
        section = sections.get(v.get("断面の記録"))
        if (row.get("対象") == "伏図の符号と位置" and row["状態"] != "確定"
                and row.get("出どころ") != "人" and not v.get("対象外") and not v.get("所属の保留") and v.get("位置_mm")
                and not v.get("回答が競合") and not v.get("位置の仮候補")
                and not v.get("競合するスパン") and row.get("理由") != "前の区分が決まるまで保留"
                and v.get("文字の向き_deg") is not None and section
                and section["値"].get("符号") == v["符号"]):
            widths = symbols._section_widths(section)
            if widths:
                marks.append((row, widths))
    if not marks:
        return {}
    shapes = [{"番号": r["番号"], "外周_mm": r["値"]["外周_mm"]} for r in supports
              if r["値"].get("外周_mm") and r["状態"] == "確定"]
    if len(shapes) < 2:
        return {}
    nested = _nested_footings(supports)
    tagged = {r["番号"] for r in supports if r["値"].get("四辺の原線")}
    index = geometry.nearby_index(supports)
    hidden = job.get("破線の根拠", {})
    usable = {i for i, (n, _) in enumerate(job["線"]) if hidden.get(n, {}).get("種類") == "破線"
              and not hidden[n].get("保留の理由") and not hidden[n].get("図の境界で保留")}
    claimed = _claimed_spans([*beams, *reserved])
    dimensions = {w for _, widths in marks for w in widths}
    strokes = [line for _, line in job["線"]]
    pairs = list(planar._pairs(strokes, max(dimensions) + symbols.WIDTH_TOL_MM, planar.PAIR_MIN_OVERLAP, hidden=usable))

    def collect(candidates, edge, chosen, claimants):
        for direction, band, limits, sources in pairs:
            width = band[1] - band[0]
            angle = planar.angle(direction)
            matching = [(r, planar.dot(r["値"]["位置_mm"], direction)) for r, widths in candidates
                        if any(abs(width-w) <= symbols.WIDTH_TOL_MM for w in widths)
                        and planar.difference(angle, r["値"]["文字の向き_deg"]) <= planar.ANGLE_TOLERANCE_DEG
                        and _near_band(r["値"], planar.normal(direction), band, edge)]
            if not matching:
                continue
            numbers = [job["線"][i][0] for i in sources]
            for start, stop in _open_intervals(direction, band, limits, shapes, nested):
                within = [r for r, at in matching if max(start) < at < min(stop)]
                if not within:
                    continue
                rails = [[planar.point_at(direction, a, side), planar.point_at(direction, b, side)]
                         for a, b, side in zip(start, stop, band)]
                ids = _supported_pair(rails, index, tagged, [strokes[i] for i in sources])
                if not ids or _is_claimed(claimed, direction, band, rails, numbers):
                    continue
                key = (ids, tuple(tuple(map(tuple, rail)) for rail in rails))
                if edge and key in taken:
                    continue
                for row in within:
                    chosen[row["番号"]][key] = {
                        "線の端_mm": rails, "線の対": numbers, "支えの記録": list(ids),
                        "幅_mm": width, "向き_deg": angle, "線の照合済み": True,
                        "線ごとの原線": [hidden[n] for n in numbers if n in hidden],
                    }
                    claimants[key].add(row["番号"])

    chosen = defaultdict(dict)
    claimants = defaultdict(set)
    taken = set()
    collect(marks, False, chosen, claimants)
    # 札の文字が梁の線の外側に添えてあり、中心だけが探索半径を少し超える札は、
    # 中心の距離で決まらなかった札に限り、文字の枠の縁から測り直す。すでに別の札が主張した対は取らない。
    taken = set(claimants)
    collect([m for m in marks if not chosen[m[0]["番号"]]], True, chosen, claimants)
    result = {}
    for row, _ in marks:
        options = chosen[row["番号"]]
        if len(options) == 1:
            key, evidence = next(iter(options.items()))
            if len(claimants[key]) == 1:
                held = row["値"].get("区分の配置待ち")
                result[row["番号"]] = {**row, "状態": "仮" if held else "確定",
                    "問いの番号": row.get("問いの番号") if held else None,
                    "理由": "断面幅・札の向きと位置・両端の支持面に合う原線の対が一組",
                    "値": {**row["値"], **evidence, "符号の札": row["番号"],
                           "支えで照合した札": row["番号"], "第4段の確認待ち": row.get("問いの番号"),
                           "第4段での状態": row["状態"], "第4段での理由": row.get("理由")}}
    return result
