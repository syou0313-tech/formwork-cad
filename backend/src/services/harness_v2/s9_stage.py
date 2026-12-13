"""保存された前段の記録を使い、寸法・面積・小口を検算する入口。"""

from collections import Counter, defaultdict, deque
from dataclasses import asdict, replace
from functools import partial
from hashlib import sha256
from math import isfinite
import re

from shapely.ops import unary_union

from . import gates, pipeline_replay, s0_intake, s2_levels, s2_spacing, s6_geometry, s6_stage, s8_stage, s9_answers, s9_checks, s9_evidence, s9_gate, s9_reread, s9_review
from .pipeline_ai import review_material
from .pipeline_stream import read_rows
from .question_payload import TEXT_ONLY, Crop, Question, answer_schema, is_unknown, shape_problem
from .question_receipt import RECEIVE

GRID_SPAN = re.compile(r"(.+)-span-([XY])-\d+$")
DIMENSION_MARK = "印を付けた寸法線"


def _data(row):
    value = (row or {}).get("値")
    return value if isinstance(value, dict) else {}


def _index(rows):
    return {row["番号"]: row for row in rows}


def _mark_number(kind, key):
    return f"S9-{kind}-{sha256(repr(key).encode()).hexdigest()[:20]}"


def _positive(value):
    return type(value) in (int, float) and isfinite(value) and value > 0


def _floor(label):
    return (s2_levels.floor_identifier(label) or label) if isinstance(label, str) and label else None


def _figure_scopes(base):
    drawings = (base.get("図の土台") or {}).get("渡す図", {})
    scopes = {}
    for number, drawing in drawings.items():
        floors = {_floor(row.get("床の階")) for row in drawing.get("階の対応", ())} - {None}
        building = drawing.get("棟") or (drawing.get("階の対応") or [{}])[0].get("棟")
        scopes[number] = (building, next(iter(floors)) if len(floors) == 1 else None)
    return drawings, scopes


def _scope(value, scopes, figure=None):
    figure = value.get("図") or figure
    building, floor = scopes.get(figure, (None, None))
    return (value.get("棟") or building, _floor(value.get("階識別子") or value.get("床の階")) or floor, figure)


def _interval(scope, direction, ends):
    if not (scope[1] and scope[2] and direction in s2_spacing.AXES and len(ends) == 2
            and all(isinstance(name, str) and name for name in ends) and ends[0] != ends[1]):
        return None
    return (*scope, direction, *sorted(ends))


def _explicit_interval(value, scopes):
    interval = value.get("比較区間")
    if not isinstance(interval, dict):
        return None
    return _interval(_scope(value, scopes), interval.get("向き"), (interval.get("始点"), interval.get("終点")))


def _span_interval(value, scopes):
    span = value.get("通り芯の区間")
    if not isinstance(span, dict):
        return None
    axes = [(axis, ends) for axis, ends in span.items() if isinstance(ends, (tuple, list)) and len(ends) == 2]
    if len(axes) != 1:
        return None
    direction, ends = axes[0]
    return _interval(_scope(value, scopes), direction, ends)


def _grid_path(neighbors, first, last):
    """通り芯の隣接区間に、分岐も重複もない経路だけを足す。"""
    paths = []
    for next_name, number in neighbors.get(first, ()):
        visited, path, name = {first}, [number], next_name
        while name not in visited:
            if name == last:
                paths.append(path)
                break
            visited.add(name)
            onward = [(end, ref) for end, ref in neighbors.get(name, ()) if end not in visited]
            if len(onward) != 1:
                break
            name, ref = onward[0]
            path.append(ref)
    return paths[0] if len(paths) == 1 else []


def _dimensions(base, symbols, supports, book, missing, tolerance):
    """同じ図・階・区間だけを合わせ、紙面の印も原記録ごとに残す。"""
    drawings, scopes = _figure_scopes(base)
    groups = defaultdict(lambda: ([], [], []))
    grid_axes = defaultdict(dict)
    grid_rows = defaultdict(list)
    generated = []
    printed = defaultdict(list)
    spacings = [r for r in base.get("records", ()) if r.get("手") == "2-4" or GRID_SPAN.fullmatch(r["番号"])]
    for row in spacings:
        value = _data(row)
        key = _explicit_interval(value, scopes)
        scope = _scope(value, scopes)
        if key is None and (match := GRID_SPAN.fullmatch(row["番号"])):
            figure, axis = match.groups()
            scope = _scope(value, scopes, figure)
            points = [book[n] for n in row["頼った値"][:2] if n in book]
            names = [_data(p).get("名前") for p in points]
            key = _interval(scope, axis, names)
            for point in points:
                data = _data(point)
                at, name = data.get("位置_紙pt"), data.get("名前")
                scale = drawings.get(figure, {}).get("縮尺_mm_per_紙pt")
                if (at is None and _positive(scale) and str(data.get("単位")).startswith("実寸 mm")
                        and type(data.get("位置")) in (int, float)):
                    at = data["位置"] / scale
                if point["状態"] == "確定" and type(at) in (int, float) and isfinite(at) and name:
                    grid_axes[figure, axis][name] = at
            if key:
                grid_rows[figure, axis].append((key[-2:], row["番号"]))
        if key is None:
            missing["S2 通り芯間の図・階・両端"] += 1
        groups[key or (row["番号"],)][0].append(row["番号"])
        numerals = value.get("寸法の数字")
        if (key and _positive(value.get("線の間隔_mm")) and isinstance(numerals, list)
                and len(numerals) == 1 and _positive(numerals[0])):
            printed[key].append((row, numerals[0]))

    def add(which, row, key, *, valid_unscoped=False):
        if key is None:
            if not valid_unscoped:
                missing[f"{row['段']} 同じ区間の向き・両端・図・階"] += 1
            key = (row["番号"],)
        groups[key][which].append(row["番号"])

    for row in symbols.get("records", ()):
        value = _data(row)
        if "寸法_mm" in value or row["対象"] == "比較する寸法":
            add(1, row, _explicit_interval(value, scopes))
    beams = supports.get("梁", ())
    handed_off = {n for row in beams for n in row["頼った値"]}
    spans = [r for r in symbols.get("スパン", ()) if r["番号"] not in handed_off]
    member_keys = {}
    for row in [*beams, *spans]:
        value = _data(row)
        key = _explicit_interval(value, scopes) or _span_interval(value, scopes)
        member_keys[row["番号"]] = key
        add(2, row, key)
    # 0-7 で印を付けた文字は、紙の両端が同じ通り芯の組に載る場合だけ比較に使う。
    for figure, drawing in drawings.items():
        original = (book.get(f"{figure}-actual-2-4b-person") or book.get(f"{figure}-actual-2-4b")
                    or book.get(f"{figure}-actual"))
        for index, mark in enumerate(drawing.get(DIMENSION_MARK, ()), 1):
            axis = {"h": "X", "v": "Y"}.get(mark.get("axis"))
            line = mark.get("line")
            if (not isinstance(line, (tuple, list)) or len(line) != 4
                    or not all(type(n) in (int, float) and isfinite(n) for n in line)):
                line = None
            if not axis and line:
                x0, y0, x1, y1 = line
                axis = "X" if abs(x1 - x0) > abs(y1 - y0) else "Y" if y0 != y1 else None
            scope = _scope({}, scopes, figure)
            ordered = sorted((at, name) for name, at in grid_axes[figure, axis].items())
            matching = [
                (i, j, first, last)
                for i, (a, first) in enumerate(ordered)
                for j, (b, last) in enumerate(ordered[i + 1:], i + 1)
                if line and s2_spacing.dimension_on([{"axis": s2_spacing.AXES[axis], "line": line}], axis, a, b)
            ]
            key = None
            if len(matching) == 1:
                i, j, first, last = matching[0]
                key = _interval(scope, axis, (first, last))
                spans = dict(grid_rows[figure, axis])
                section = [spans.get(tuple(sorted((ordered[k][1], ordered[k + 1][1])))) for k in range(i, j)]
                if key and all(section) and not groups[key][0]:
                    groups[key][0].extend(section)
            position = (original or {}).get("根拠の位置") or {}
            number = _mark_number("dimension", (figure, index))
            derived = s9_checks.make_check(
                number, "9-1", "伏図の寸法線", {"寸法_mm": mark.get("value"), "図": figure,
                                          "寸法線の順番": index, "寸法文字の範囲_紙pt": mark.get("寸法文字の範囲_紙pt")},
                "確定" if original and original["状態"] == "確定" else "仮",
                "実寸化で印を付けた寸法の文字", [original] if original else (),
            )
            derived["根拠の位置"] = s9_evidence.marked_location(
                position.get("頁", figure), mark.get("寸法文字の範囲_紙pt"), drawing,
                bool(original and original["状態"] == "確定"),
            )
            generated.append(derived)
            book[number] = derived
            add(1, derived, key, valid_unscoped=True)
            if key is None:
                missing["S2 印を付けた寸法線と通り芯の両端の対応"] += 1

    for key, sources in printed.items():
        if groups[key][1]:
            continue
        for row, numeral in sources:
            derived = s9_checks.make_check(
                f"{row['番号']}-S9-text", "9-1", "伏図の寸法文字",
                {"寸法_mm": numeral, "図": key[2]}, "確定", "通り芯間で観測した寸法の原文", [row],
            )
            derived["根拠の位置"] = row["根拠の位置"]
            generated.append(derived)
            book[derived["番号"]] = derived
            add(1, derived, key)

    # 旧の土台は棟名を渡さない。同じ図・階の棟がひとつに決まる時だけつなぐ。
    buildings = defaultdict(set)
    for key in groups:
        if len(key) > 1 and key[0]:
            buildings[key[1:3]].add(key[0])
    for key in list(groups):
        if len(key) > 1 and key[0] is None and len(names := buildings[key[1:3]]) == 1:
            sections = groups.pop(key)
            for target, values in zip(groups[(next(iter(names)), *key[1:])], sections):
                target.extend(values)
    neighbors = defaultdict(lambda: defaultdict(list))
    for key, (grid, _, _) in groups.items():
        if len(key) == 6:
            first, last = key[-2:]
            for number in grid:
                neighbors[key[:-2]][first].append((last, number))
                neighbors[key[:-2]][last].append((first, number))

    jobs = {}
    for interval, columns in groups.items():
        grid, written, members = [tuple(dict.fromkeys(col)) for col in columns]
        if not grid and members and len(interval) == 6:
            grid = tuple(_grid_path(neighbors[interval[:-2]], *interval[-2:]))
        if not grid or any(book[n]["状態"] != "確定" or _data(book[n]).get("単位") != "mm" for n in grid):
            missing["S2 同じ区間の確定した通り芯間"] += 1
        if not written or any(not _positive(_data(book[n]).get("寸法_mm")) for n in written):
            missing["S4 同じ区間の寸法_mm"] += 1
        alignments = {n: _member_comparison(book[n], member_keys[n], book, scopes, tolerance) for n in members}
        if not members or any(not _positive(_data(row).get("比較用の長さ_mm")) for row in alignments.values()):
            missing["S5 同じ区間の比較用の長さ_mm"] += 1
        number = _mark_number("length", interval)
        jobs[number] = (grid, written, members, member_keys, scopes)
    return jobs, spacings, generated


def _member_comparison(row, key, book, scopes, tolerance):
    value = _data(row)
    if _positive(value.get("比較用の長さ_mm")):
        return row
    length, refs = s9_evidence.member_length(value, key, book, lambda data: _scope(data, scopes), tolerance)
    return {**row, "値": {**value, "比較用の長さ_mm": length}, "比較の支え": refs}


def _dimension_check(number, job, book, tolerance):
    grid, written, members, member_keys, scopes = job
    spans = [book[n] for n in grid]
    spans = [{**r, "値": {**_data(r), "値": _data(r)["線の間隔_mm"]}}
             if _positive(_data(r).get("線の間隔_mm")) else r for r in spans]
    measured_spans = [
        {**r, "状態": "確定"}
        if r["状態"] == "不明" and r["出どころ"] == "線+文字"
        and _data(r).get("単位") == "mm" and _positive(_data(r).get("線の間隔_mm")) else r
        for r in spans
    ]
    explicit = [_explicit_interval(_data(r), scopes) for r in spans]
    if len(spans) > 1 and explicit[0] and all(key == explicit[0] for key in explicit[1:]):
        # 同じ区間の複数の読みを、別の区間として足さない。
        spans = [{**r, "状態": "不明"} for r in spans]
        measured_spans = spans
    comparisons = []
    for numbers, field in ((written, "寸法_mm"), (members, "比較用の長さ_mm")):
        rows = ([book[n] for n in numbers] if field == "寸法_mm" else
                [_member_comparison(book[n], member_keys[n], book, scopes, tolerance) for n in numbers])
        # 複数の行を足すのは、それぞれが別の部分であると上流が明示した場合だけ。
        parts = [_data(r).get("区間内の順番") for r in rows]
        ambiguous_parts = len(rows) > 1 and (
            any(type(p) is not int for p in parts) or sorted(parts) != list(range(1, len(rows) + 1))
        )
        comparisons.append([
            {**r, "値": {field: None if ambiguous_parts else _data(r).get(field)}} for r in rows
        ])
    result = s9_checks.compare_dimensions(number, spans, *comparisons, tolerance_mm=tolerance)
    if measured_spans != spans:
        measured_text = s9_checks.compare_dimensions(number, measured_spans, comparisons[0], (), tolerance_mm=tolerance)[0]
        if measured_text["確かめ"] == "通らない":
            result[0] = measured_text
    result[-1]["頼った値"].extend(dict.fromkeys(
        n for row in comparisons[-1] for n in row.get("比較の支え", ()) if n not in result[-1]["頼った値"]
    ))
    return result


def _polygon_input(row, *, outline=False):
    value = _data(row)
    if "輪郭_mm" not in value and row.get("手") in ("6-0", "6-5", "6-6"):
        # この手の外周は閉じた多角形から終点だけを省いて保存する。
        exterior = value.get("外周_mm")
        if isinstance(exterior, (tuple, list)) and len(exterior) >= 3:
            ring = list(exterior)
            if ring[0] != ring[-1]:
                ring.append(ring[0])
            value = {**value, "輪郭_mm": ring}
    if outline and value.get("閉じない辺_mm"):
        value = {**value, "輪郭_mm": None}
    return {**row, "値": value}


def _areas(base, shape, book, missing, tolerance):
    drawings, scopes = _figure_scopes(base)
    groups = defaultdict(lambda: ([], [], []))
    regions = [
        row for row in shape.get("床", ())
        if row["対象"] not in ("床の面積の検算", "床の閉じない辺")
    ]
    outlines = [r for r in shape.get("records", ()) if r.get("手") == "6-0" or r["対象"] == "建物の外形"]
    outer = [r for r in shape.get("records", ()) if r["対象"] == "外周の寸法"]
    dimensions = defaultdict(list)
    for row in shape.get("records", ()):
        value = _data(row)
        if row.get("手") == "6-1" and "端_mm" in value and "寸法_mm" in value:
            dimensions[_scope(value, scopes)].append(row["番号"])
    footprints = defaultdict(list)
    for key in ("梁", "支え"):
        for row in shape.get(key, ()):
            value = _data(row)
            if row["状態"] == "確定" and value.get("外周_mm"):
                footprints[_scope(value, scopes)].append(row["番号"])
    jobs = {}
    for rows, which in ((outlines, 0), (regions, 1), (outer, 2)):
        for row in rows:
            scope = _scope(_data(row), scopes)
            if not scope[1]:
                missing["S6 区画・外形の階識別子"] += 1
            groups[scope if scope[1] else (*scope, row["番号"])][which].append(row["番号"])
    for key, (outlines_ids, region_ids, outer_ids) in groups.items():
        if len(outlines_ids) != 1 or not _data(_polygon_input(book[outlines_ids[0]], outline=True)).get("輪郭_mm"):
            missing["S6 階の閉じた外形"] += 1
            candidates = [n for n in [*outer_ids, *outlines_ids] if _data(book[n]).get("外周の寸法_mm")]
            native = s9_evidence.outer_dimensions(
                book[outlines_ids[0]] if len(outlines_ids) == 1 else None,
                [book[n] for n in dimensions[key]], tolerance,
            ) if not candidates else None
            if len(candidates) != 1 and native is None:
                missing["S6 外周二方向の寸法_mm"] += 1
        if not region_ids:
            missing["S6 階の区画の一覧"] += 1
        missing["S6 区画の閉じた輪郭_mm"] += sum(
            not _data(_polygon_input(book[n])).get("輪郭_mm") for n in region_ids
        )
        # 6-5 は梁・柱の平面を除いて床を区切っている。空所との混同を避ける。
        occupied = footprints[key] if any(book[n]["対象"] == "床の範囲" for n in region_ids) else []
        jobs[_mark_number("area", key)] = (
            outlines_ids, region_ids, outer_ids, occupied, dimensions.get(key, ()), key[2], drawings.get(key[2], {}),
        )
    used_footprints = [book[n] for job in jobs.values() for n in job[3]]
    return jobs, [*outlines, *regions, *outer, *used_footprints]


def _area_check(number, job, book, failed, pct, m2, tolerance):
    outlines, regions, outer, occupied, dimensions = ([book[n] for n in ids] for ids in job[:5])
    figure, drawing = job[5:]
    outline = _polygon_input(outlines[0], outline=True) if len(outlines) == 1 else None
    options = [r for r in [*outer, *outlines] if _data(r).get("外周の寸法_mm")]
    alternative = (s9_evidence.outer_dimensions(outline, dimensions, tolerance)
                   if not options and not _data(outline).get("輪郭_mm") else None)
    partitions = [_polygon_input(r) for r in regions]
    if occupied:
        polygons = [p for r in occupied if (p := s6_geometry.polygon_of(_data(r).get("外周_mm"))) is not None]
        for i, polygon in enumerate(s6_geometry.parts(unary_union(polygons), "Polygon"), 1):
            partitions.append(s9_checks.make_check(
                f"{number}-occupied-{i}", "9-2", "柱と梁が占める区画",
                {"輪郭_mm": list(polygon.exterior.coords), "穴_mm": [list(r.coords) for r in polygon.interiors]},
                "確定", "床の区画は柱と梁が占める所を含まない", occupied,
            ))
    result = s9_checks.compare_areas(
        number, partitions, outline, outer_dimensions=options[0] if len(options) == 1 else alternative,
        reread_failed=failed, area_tol_pct=pct, area_tol_m2=m2,
    )
    # 複数の外形を勝手に選ばず、候補を検算の参照に残す。
    proxies = {r["番号"]: r["頼った値"] for r in partitions[len(regions):]}
    if alternative:
        proxies[alternative["番号"]] = alternative["頼った値"]
    for row in result["records"]:
        value = row["値"]
        row["頼った値"] = list(dict.fromkeys(n for ref in row["頼った値"] for n in proxies.get(ref, (ref,))))
        if "照合先の記録" in row:
            row["照合先の記録"] = list(dict.fromkeys(
                n for ref in row["照合先の記録"] for n in proxies.get(ref, (ref,))
            ))
        value["区画"] = list(dict.fromkeys(n for ref in value["区画"] for n in proxies.get(ref, (ref,))))
    row = result["records"][-1]
    row["頼った値"] = list(dict.fromkeys([*row["頼った値"], *(r["番号"] for r in [*outlines, *outer, *occupied])]))
    for q in result["questions"]:
        q["頼った値"] = list(dict.fromkeys(n for ref in q["頼った値"] for n in proxies.get(ref, (ref,))))
    return s9_evidence.area_crops(result, outline, regions, drawing, figure)


def _open_ends(support, shape, height, matching, report_counts, missing, book):
    members, aliases, related = s8_stage._members(s6_stage.member_supports(support, shape), shape, height)
    sources = {row["番号"]: book[row["番号"]] for row in members.values()}
    comparison_rows = {_data(r).get("部材の番号"): r for r in matching.get("部材の突き合わせ", ())}
    for number, row in comparison_rows.items():
        if isinstance(number, str) and number not in sources:
            missing["S8 照合した部材の元記録"] += 1
            sources[number] = {**row, "番号": number, "状態": "不明", "頼った値": [row["番号"]]}
    report_counts = list(_index([*height.get("小口の集計", ()), *report_counts]).values())
    report_by_member = defaultdict(list)
    for row in report_counts:
        row = book.get(row["番号"], row)
        number = _data(row).get("部材の番号")
        link = aliases.get(number)
        if link:
            number = members[link[0]]["番号"]
        if isinstance(number, str):
            row = {**row, "値": {**_data(row), "部材の番号": number}}
        report_by_member[number].append(row)
    prepared, contact_refs = [], {}
    for number, source in sources.items():
        link = aliases.get(number)
        all_rows = [book[n] for n in related[link[0]]] if link else [source]
        complete = [r for r in all_rows if _data(r).get("辺の一覧を確認") is True
                    and (r.get("辺ごとの接する物") or _data(r).get("辺ごとの接する物"))]
        with_edges = [r for r in all_rows if r.get("辺ごとの接する物") or _data(r).get("辺ごとの接する物")]
        preferred = complete[-1] if complete else max(
            with_edges, key=lambda r: len(r.get("辺ごとの接する物") or _data(r).get("辺ごとの接する物")),
            default=source,
        )
        edges = preferred.get("辺ごとの接する物") or _data(preferred).get("辺ごとの接する物") or []
        if not complete:
            missing[f"{preferred['段']} 全ての面の辺と接する物"] += 1
        reports = report_by_member[number]
        if (len(reports) != 1 or type(_data(reports[0]).get("小口の件数")) is not int
                or _data(reports[0])["小口の件数"] < 0):
            missing["S11 部材別の小口の件数"] += 1
        prepared.append({**source, "辺ごとの接する物": edges, "状態": (
            preferred["状態"] if source["状態"] == "確定" else source["状態"]
        ) if complete else "不明"})
        matched = comparison_rows.get(number)
        contact_refs[number] = [preferred["番号"], *([matched["番号"]] if matched else [])]
    contact_sources = {number: refs[0] for number, refs in contact_refs.items()}
    result = s9_checks.compare_open_ends(prepared, [r for rows in report_by_member.values() for r in rows])
    if not result["records"]:
        missing["S5〜S8 小口を確かめる部材の台帳"] += 1
        row = s9_checks.make_check("S9-ends", "9-2b", "小口の照合元", {"検査": "小口の件数"},
                                   "不明", "小口を確かめる部材の台帳がない")
        inquiry = s9_checks.human_question(row, "I3", "小口を確かめる部材を選んでください")
        row["問いの番号"] = inquiry["番号"]
        result = {"records": [row], "questions": [inquiry]}
    for row in result["records"]:
        refs = contact_refs.get(row["値"].get("部材の番号"), ())
        report_refs = [n for r in report_by_member.get(row["値"].get("部材の番号"), ())
                       for n in r["頼った値"] if r["出どころ"] == "検算"]
        row["頼った値"] = list(dict.fromkeys([*row["頼った値"], *refs, *report_refs]))
    by_number = _index(result["records"])
    for q in result["questions"]:
        check = by_number[q["頼った値"][0]]
        q["頼った値"].extend(n for n in check["頼った値"] if n not in q["頼った値"])
        q["辺の元記録"] = contact_sources.get(check["値"].get("部材の番号"))
        if q.get("確かめる辺") is not None:
            q["選べる辺"] = s9_answers.edge_options(q, book)
    return result, [*sources.values(), *report_counts]


def _crop(data):
    return Crop(data["page"], tuple(data["box_pt"]) if data.get("box_pt") else None,
                tuple(tuple(b) for b in data.get("marks", ())))


def _prior_reads(results):
    """照会番号、段で採用した記録と人への問いから、元の資料を引けるようにする。"""
    found = defaultdict(dict)
    for result in results:
        for receipt in read_rows(result, "質問の記録"):
            material = receipt.get("資料") or {}
            qid = material.get("qid")
            origin = material.get("origin") if qid == "Q11" else qid
            if origin not in RECEIVE or origin == "Q12":
                continue
            answer = (receipt.get("AI の問い") or {}).get("答え")
            if not isinstance(answer, dict):
                continue
            try:
                if is_unknown(origin, answer):
                    continue
            except (KeyError, TypeError):
                # 作りかけの旧い記録も読み直しの前提を満たさなければ人へ回す。
                continue
            trials = [t for t in receipt.get("試行", ()) if not t.get("呼ばなかった") and t.get("型") == qid]
            if not trials:
                continue
            session = trials[-1].get("番号")
            info = {"型": origin, "照会": session, "元の切り出し": material.get(
                "reread_crops" if qid == "Q11" else "crops", ()), "見せる値": material.get("shown", {}),
                    "検査の値": material.get("checks", {}), "原文": material.get("literal", {}),
                    "元の答え": answer, "問い番号": material.get("number"), "図": material.get("drawing"),
                    "実寸への倍率": material.get("mm_per_pt"),
                    "値の欄": material.get("値の欄"), "読み直しの文字資料": material.get("reread_shown")}
            adopted = receipt.get("採用した段の記録", ())
            for number in [material.get("number"), *(r.get("番号") for r in adopted), *(r.get("問い") for r in adopted)]:
                if number:
                    found[number][session] = info
    return found


def _find_original(finding, book, prior):
    queue = deque(finding["頼った値"])
    visited = set()
    candidates = {}
    while queue and not candidates:
        for _ in range(len(queue)):
            number = queue.popleft()
            if number in visited or number not in book:
                continue
            visited.add(number)
            row = book[number]
            if info := row.get("読み直し"):
                candidates[(number, info.get("照会"))] = (row, info)
                continue
            for key in (number, row.get("問いの番号"), row.get("項目の問いの番号")):
                for session, info in prior.get(key, {}).items():
                    candidates[(number, session)] = (row, info)
            queue.extend(row["頼った値"])
    if len(candidates) != 1:
        return finding, {}
    return next(iter(candidates.values()))


def _reread(finding, book, prior, reader, missing):
    source, info = _find_original(finding, book, prior)
    qid = info.get("型")
    before = source.get("AI の答え")
    if before is None:
        before = info.get("元の答え")
    original = {**source, "AI の答え": before}
    crops = tuple(_crop(c) for c in info.get("元の切り出し", ()) if c.get("page") is not None)
    shown = info.get("見せる値") or {}
    alternate = info.get("読み直しの文字資料")
    if qid in TEXT_ONLY and (not alternate or alternate == shown):
        alternate = None
    base = Question(qid, info.get("問い番号") or source["番号"], source["対象"], info.get("図") or "元の図",
                    crops=crops, shown=shown, checks=info.get("検査の値") or {}, literal=info.get("原文") or {},
                    reread_shown=alternate, mm_per_pt=info.get("実寸への倍率"))
    reread = base.for_reread(before)
    changed = reread.reread_crops if reread.reread_crops != crops else ()
    material = alternate if qid in TEXT_ONLY else [asdict(c) for c in changed]
    candidate = s9_reread.reread_request(finding["番号"], qid, crop=material, context=alternate or shown)
    if not qid or not info.get("照会") or before is None:
        required_stage = source["段"]
        if required_stage == "S9":
            required_stage = {"9-1": "S2〜S5", "9-2": "S6"}.get(finding.get("手"), required_stage)
        missing[f"{required_stage} 読み直す箇所の元の型・答え・照会番号"] += 1
    elif not material:
        label = "別の文字資料" if qid in TEXT_ONLY else "元の紙面の切り出し"
        missing[f"{source['段']} 読み直せる{label}"] += 1
    result = s9_reread.run_reread(
        candidate, original, finding, original_attempt=info.get("照会"),
        read=partial(reader, original=reread) if reader and getattr(reader, "uses_question", False)
        else reader,
        validate=lambda kind, answer, _: shape_problem(base, answer, answer_schema(kind)),
        check=lambda answer, _: _verified_read(base, answer),
    )
    row = result["record"]
    if reader and hasattr(reader, "send_counts"):
        calls = reader.send_counts.get(candidate["番号"], 0)
    else:
        calls = len(row["AI の試行"])
    if row["状態"] != "確定":
        for q in result["questions"]:
            q.update({"読み直した元記録": source["番号"], "読み直した欄": {
                "型": info.get("型"), "値の欄": info.get("値の欄"), "見せる値": shown,
            }})
            # 画面で選べる候補（0 から数えた位置）。受け取りが元の記録の欄に書き戻せる値だけ。
            q["採れる候補"] = s9_reread.takeable_choices(q.get("候補") or (), source, q["読み直した欄"])
        return result, None, calls
    selected = row["値"]["読み直しの値"]
    value = s9_reread.replacement_value(source, info, selected)
    if value is None:
        s9_reread.hold_replacement(result, source, "読み直した答えと元の値の欄が対応しない")
        return result, None, calls
    adopted = {**source, "値": value, "AI の答え": row["AI の答え"], "出どころ": "AI:Q11",
               "差し替え": row["差し替え"], "AI の問い": {"番号": candidate["番号"], "状態": "閉じた"}}
    return result, adopted, calls


def _verified_read(question, answer):
    if is_unknown(question.base, answer):
        return None
    checked = RECEIVE[question.base](question, answer, s0_intake.ACTUAL_TOLERANCE_MM)
    return checked.value if checked.comparison == "通った" and not checked.problem else None


def question_port(ai, *, previous_reviews=None):
    """読み直しと画像を伴わない審査を共通の質問台帳へつなぐ。"""
    def ask(request):
        previous = {k: dict(v) for k, v in (previous_reviews or {}).items()}
        for key, values in (request.get("前段の結果") or {}).items():
            target = previous.setdefault(key, {})
            for name, value in values.items():
                if value or name not in target:
                    target[name] = value
        material = review_material(request, previous, "S9")
        shown = {key: material[key] for key in ("表", "門の数", "検算", "前段の結果")}
        shown["段の名前"] = request["段の名前"]
        question = Question("Q12", request["番号"], "検算", "段の表", shown=shown,
                            checks={"review_facts": shown["検算"]}, depends=tuple(request["頼った値"]),
                            stage="S9", step="9-4")
        reply = ai.submit(question, native=True).result()
        calls = sum(not t.get("呼ばなかった") for t in ai.receipts[question.number]["試行"])
        answer = reply.ai_question["答え"]
        return {**(answer if answer is not None else {"失敗": reply.record["理由"]}), "送信回数": calls}

    def read(request, *, different_from, original):
        question = replace(original, number=request["番号"], stage="S9", step="9-3")
        reply = ai.submit(question, native=True).result()
        attempts = [t for t in ai.receipts[question.number]["試行"] if not t.get("呼ばなかった")]
        read.send_counts[question.number] = len(attempts)
        answer = reply.ai_question["答え"]
        if not attempts or answer is None:
            return question.number, {"失敗": reply.ai_question.get("理由") or reply.record["理由"]}
        return attempts[-1]["番号"], answer

    ask.checks_shape = True
    read.uses_question = True
    read.send_counts = {}
    ask.read = read
    return ask


def _question_groups(questions):
    groups = defaultdict(list)
    for q in _index(questions).values():
        shown = q.get("見せる図") or [{}]
        page = q.get("頁") or shown[0].get("頁")
        groups[page, q["理由"], q["入力の型"]].append({**q, "頁": page})
    return groups


def _bundle_number(key):
    return _mark_number("確認", key)


def _bundle(questions, rows):
    affected = defaultdict(list)
    for row in rows:
        if number := row.get("問いの番号"):
            affected[number].append(row)
    groups = _question_groups(questions)
    for items in groups.values():
        for q in items:
            q["差し替える記録"] = [r["番号"] for r in affected[q["番号"]]]
    bundled = []
    for key, items in groups.items():
        first = items[0]
        if len(items) == 1:
            bundled.append(first)
            continue
        number = _bundle_number(key)
        pending = [q for q in items if q["状態"] in s9_gate.OPEN_QUESTION_STATES]
        state = "開いている" if any(q["状態"] == "開いている" for q in pending) else (
            pending[0]["状態"] if pending else first["状態"]
        )
        bundled.append({**first, "番号": number, "対象": "同じ頁と理由の確認", "状態": state,
                        "項目": items, "答え": None, "受ける形": {"項目": "各箇所の番号で回答"},
                        "頼った値": list(dict.fromkeys(n for item in items for n in item["頼った値"]))})
        for item in pending:
            for row in affected[item["番号"]]:
                row["項目の問いの番号"] = item["番号"]
                row["問いの番号"] = number
    return bundled


def _dependents(book, changed):
    children = defaultdict(set)
    for row in book.values():
        for ref in row["頼った値"]:
            children[ref].add(row["番号"])
    affected = set(changed)
    pending = list(affected)
    while pending:
        fresh = children[pending.pop()] - affected
        affected.update(fresh)
        pending.extend(fresh)
    return affected


def _replay(book, changes, replay):
    affected = _dependents(book, changes) - changes.keys()
    if not affected:
        return dict(changes)
    if replay is None:
        return None
    refreshed = replay(dict(changes), tuple(sorted(affected)))
    if refreshed is None:
        return None
    records = _index(refreshed)
    if records.keys() != affected:
        return None
    return {**changes, **records}


def _answered_changes(question, accepted, change, book, apply_location):
    if change:
        return {change["番号"]: change}
    if question["入力の型"] != "I2" or apply_location is None:
        return {}
    originals = {n: book[n] for n in question["頼った値"] if n in book and book[n]["段"] == "S6"}
    proposed = apply_location(question, accepted["値"], originals)
    if not proposed:
        return {}
    replacements = _index(proposed)
    if not replacements.keys() <= originals.keys():
        return {}
    return {n: s9_answers.with_answer(originals[n], row, accepted["答えの記録"])
            for n, row in replacements.items()}


def _first_source(row, book):
    queue = deque(row.get("頼った値", ()))
    visited, sources = set(), []
    while queue:
        number = queue.popleft()
        if number in visited or number not in book:
            continue
        visited.add(number)
        source = book[number]
        if source["段"] == "S9":
            queue.extend(source["頼った値"])
        else:
            sources.append(source)
    return min(sources, key=lambda r: int(r["段"][1:]), default=None)


def _previous_results(sources, prior_records, previous_reviews):
    """前段の門と、原番号で照会できる数表を審査へつなぐ。"""
    previous = {stage: dict(values) for stage, values in (previous_reviews or {}).items()}
    prior_rows = defaultdict(dict)
    for row in prior_records:
        prior_rows[row["段"]][row["番号"]] = row
    for stage, source in zip(("S2", "S3", "S4", "S5", "S6", "S7", "S8"), sources):
        prior_rows[stage].update(_index(source.get("審査の元記録", ())))
        prior_rows[stage].update(_index(source.get("records", ())))
        context = previous.setdefault(stage, {})
        context.setdefault("門の数", source.get("gate") or {})
        context.setdefault("検算", (source.get("審査に渡した表") or {}).get("検算", ()))
    for stage, upstream in prior_rows.items():
        context = previous.setdefault(stage, {})
        table = {r["番号"]: r for r in context.get("表", ()) if "番号" in r}
        table.update((n, entry) for n, row in upstream.items() if (entry := s9_gate.result_row(row)))
        context["表"] = list(table.values())
        context.setdefault("門の数", {})
        context.setdefault("検算", ())
    return previous


def run_stage(base, list_result, symbol_result, support_result, shape_result, height_result, match_result, *,
              reader=None, reviewer=None, answers=None, previous_gate=None, prior_records=(), remeasure=None,
              min_ratio=gates.EXIT_MIN_RATIO, max_open=gates.EXIT_MAX_OPEN, reread_failed=(),
              tolerance_mm=s9_checks.DIMENSION_TOL_MM, area_tol_pct=s9_checks.AREA_TOL_PCT,
              area_tol_m2=s9_checks.AREA_TOL_M2, report_counts=(), report_lines=(), prior_receipts=(),
              previous_reviews=None, replay=None, apply_location=None, replay_floor=None):
    """S2〜S8 から検算の記録、人への問い、段の門と帳票用の測定を返す。"""
    answers = answers or {}
    prior_records = list(prior_records)
    report_lines = list(report_lines)
    report_summaries = s9_evidence.report_counts_from_lines(report_lines)
    report_counts = [*report_counts, *report_summaries]
    sources = (base, list_result, symbol_result, support_result, shape_result, height_result, match_result)
    keys = ("records", "スパン", "梁の高さ", "柱の高さ", "床の高さ", "床の辺", "小口の集計",
            "部材の突き合わせ", "棚", "手拾いの記録", *s8_stage.MEMBER_KEYS)
    book = _index([*prior_records, *(r for source in sources for r in source.get("審査の元記録", ())),
                   *(r for source in sources for name in keys for r in source.get(name, ())),
                   *match_result.get("棚を再照合した部材", ()), *report_lines, *report_counts])
    manual = [r for r in book.values() if r["状態"] == "手拾い"]
    missing = Counter()
    lengths, spacing, generated = _dimensions(base, symbol_result, support_result, book, missing, tolerance_mm)
    areas, area_sources = _areas(base, shape_result, book, missing, tolerance_mm)

    checked_lengths = {n: _dimension_check(n, job, book, tolerance_mm) for n, job in lengths.items()}
    failed = set(reread_failed)
    checked_areas = {n: _area_check(n, job, book, failed, area_tol_pct, area_tol_m2, tolerance_mm) for n, job in areas.items()}
    if not checked_lengths:
        missing["S2 通り芯間・寸法・部材の照合元"] += 1
        checked_lengths["S9-dimensions"] = s9_checks.compare_dimensions(
            "S9-dimensions", (), (), (), tolerance_mm=tolerance_mm,
        )
    if not checked_areas:
        missing["S6 外形・区画の照合元"] += 1
        checked_areas["S9-area"] = _area_check("S9-area", ([], [], [], [], [], None, {}), book, failed, area_tol_pct, area_tol_m2, tolerance_mm)

    reread_checks = [r for pool in [*checked_lengths.values(), *(v["records"] for v in checked_areas.values())]
                    for r in pool]
    candidates = {r["番号"]: r for r in reread_checks if _data(r).get("戻す手") == "9-3"}
    previous_routes = match_result.get("戻す手", ())
    for route in previous_routes:
        if route.get("手") != "9-3":
            continue
        number = route["根拠の記録"]
        finding = book.get(number)
        if finding is None:
            missing["S8 読み直しを指した元記録"] += 1
            finding = {**s9_checks.make_check(number, "8-3", "突き合わせからの読み直し",
                                             {}, "不明", "読み直しを指した元の記録が無い",
                                             refs=route.get("頼った値", ())), "段": "S8"}
        candidates[number] = finding

    prior = _prior_reads((*sources, {"質問の記録": prior_receipts})) if candidates else {}
    reads, read_questions, replacements, routes = [], {}, {}, []
    read_results = {}
    sent = 0
    for finding in candidates.values():
        result, replacement, calls = _reread(finding, book, prior, reader, missing)
        row = result["record"]
        reads.append(row)
        sent += calls
        if replacement:
            replacements[replacement["番号"]] = replacement
            read_results[finding["番号"]] = (result, book[replacement["番号"]])

        else:
            read_questions[finding["番号"]] = result["questions"]
            if finding.get("手") == "9-2":
                failed.add(finding["番号"])

    if replacements:
        refreshed = _replay(book, replacements, replay)
        if refreshed is None:
            for number, (result, original) in read_results.items():
                s9_reread.hold_replacement(result, original, "差し替えに頼る元の段の再実行が未接続")
                read_questions[number] = result["questions"]
                if candidates[number].get("手") == "9-2":
                    failed.add(number)
            replacements = {}
        else:
            replacements = refreshed
            for result, source in read_results.values():
                row = result["record"]
                routes.append({"段": source["段"], "手": source.get("手"), "続き": "9-1",
                               "差し替える記録": source["番号"], "根拠の記録": row["番号"],
                               "頼った値": row["頼った値"]})
    affected = set(replacements)
    book.update(replacements)
    ends, end_sources = _open_ends(support_result, shape_result, height_result, match_result, report_counts, missing, book)
    answered, human_changed, answers_to_check = {}, set(), {}
    refused = {}  # 受けなかった答えの理由。問いは開いたまま、理由を問いに残す（黙って捨てない）
    shape_updates = {}
    removed_area_refs = set()
    if answers:
        initial_areas = [
            _area_check(name, areas[name], book, failed, area_tol_pct, area_tol_m2, tolerance_mm)
            if name in areas and failed.intersection(r["番号"] for r in output["records"]) else output
            for name, output in checked_areas.items()
        ]
        locations = [q for output in initial_areas for q in output["questions"]]
        location_checks = {q["頼った値"][0] for q in locations}
        check_ids = {
            row["番号"] for row in [*ends["records"],
                                    *(row for rows in checked_lengths.values() for row in rows),
                                    *(row for result in initial_areas for row in result["records"])]
        }
        initial = [*locations, *ends["questions"],
                   *(q for n, questions in read_questions.items() if n not in location_checks for q in questions)]
        drawings, _ = _figure_scopes(base)
        groups = _question_groups(initial)
        for question, answer in s9_answers.answer_items(groups, answers, _bundle_number):
            accepted, change = s9_answers.apply_answer(question, answer, book, drawings)
            if not accepted:
                refused[question["番号"]] = s9_answers.refusal(question, answer)
                continue
            answered[question["番号"]] = accepted
            if replay_floor and (native := s9_answers.native_floor_answer(question, answer)):
                question_id, submission, source = native
                revised = replay_floor(shape_result, question_id, submission)
                if revised is None:
                    continue
                old_rows = _index(shape_result.get("records", ()))
                new_rows = _index(revised.get("records", ()))
                changed = {n: r for n, r in new_rows.items() if r != old_rows.get(n)}
                removed = old_rows.keys() - new_rows.keys()
                if source in removed and (confirmed := [n for n, r in changed.items()
                        if r["対象"] == "床の範囲" and r["状態"] == "確定"]):
                    old = old_rows[source]
                    resolution = s9_answers.with_answer(old, {
                        **old, "対象": "解消した床の閉じない辺", "状態": "確定", "確かめ": "通った",
                        "理由": "原線で閉じた区画を確かめた", "頼った値": [*old["頼った値"], *confirmed],
                        "値": {"閉じない辺_mm": [], "閉じた区画の記録": confirmed},
                    }, accepted["答えの記録"])
                    changed[source] = resolution
                    revised = {**revised, "records": [*revised["records"], resolution]}
                    removed.remove(source)
                if (_dependents(book, removed) - removed) - changed.keys():
                    accepted["再実行待ちの記録"] = sorted(removed)
                    continue
                resolved_replay = partial(replay, revised_stages={"S6": revised}) if replay else None
                refreshed = _replay(book, changed, resolved_replay)
                if refreshed is None:
                    accepted["再実行待ちの記録"] = sorted(changed)
                    continue
                shape_updates.update(changed)
                replacements.update(refreshed)
                book.update(refreshed)
                human_changed.update(refreshed)
                removed_area_refs.update(removed)
                shape_result = revised
                height_result = pipeline_replay.overlay(height_result, refreshed)
                match_result = pipeline_replay.overlay(match_result, refreshed)
                answers_to_check[question["番号"]] = {question["頼った値"][0]}
                continue
            changes = _answered_changes(question, accepted, change, book, apply_location)
            if not changes:
                continue
            refreshed = _replay(book, changes, replay)
            if refreshed is not None:
                replacements.update(refreshed)
                book.update(refreshed)
                human_changed.update(refreshed)
                answers_to_check[question["番号"]] = check_ids.intersection(question["頼った値"])
            else:
                accepted["再実行待ちの記録"] = list(changes)
    affected.update(human_changed)
    recalculated = []
    if shape_updates or removed_area_refs:
        for key in list(missing):
            if key.startswith(("S6 区画", "S6 階の", "S6 外周")):
                del missing[key]
        updated_areas, area_sources = _areas(base, shape_result, book, missing, tolerance_mm)
        checked_areas = {
            number: checked_areas[number] if job == areas.get(number)
            and not affected.intersection(n for ids in job[:5] for n in ids)
            else _area_check(number, job, book, failed, area_tol_pct, area_tol_m2, tolerance_mm)
            for number, job in updated_areas.items()
        }
        areas = updated_areas
        replacements.update(shape_updates)
    for name, job in lengths.items():
        if affected.intersection(n for row in checked_lengths[name] for n in row["頼った値"]):
            previous = checked_lengths[name]
            fresh = _dimension_check(name, job, book, tolerance_mm)
            for old, replacement in zip(previous, fresh):
                if affected.intersection(old["頼った値"]):
                    recalculated.append(replacement["番号"])
            checked_lengths[name] = [new if affected.intersection(old["頼った値"]) else old
                                     for old, new in zip(previous, fresh)]
    for name, job in areas.items():
        prior_area = checked_areas[name]["records"]
        if affected.intersection(n for ids in job[:5] for n in ids) or failed.intersection(r["番号"] for r in prior_area):
            checked_areas[name] = _area_check(name, job, book, failed, area_tol_pct, area_tol_m2, tolerance_mm)
            recalculated.extend(r["番号"] for r in checked_areas[name]["records"]
                                if affected.intersection(r["頼った値"]))
    for name, output in checked_areas.items():
        # 一致した再読も差を消す根拠にはならない。再検算で残った箇所を人へ回す。
        remaining = {row["番号"] for row in output["records"] if _data(row).get("戻す手") == "9-3"}
        if remaining and remaining.intersection(candidates):
            failed.update(remaining)
            if name in areas:
                checked_areas[name] = _area_check(name, areas[name], book, failed, area_tol_pct, area_tol_m2, tolerance_mm)

    if shape_updates or removed_area_refs:
        ends, end_sources = _open_ends(support_result, shape_result, height_result, match_result, report_counts,
                                      Counter(), book)
    elif human_changed:
        fresh_ends, _ = _open_ends(support_result, shape_result, height_result, match_result, report_counts, Counter(), book)
        changed_ends = {r["番号"] for r in ends["records"] if human_changed.intersection(r["頼った値"])}
        ends["records"] = [
            fresh if fresh["番号"] in changed_ends else old
            for old, fresh in zip(ends["records"], fresh_ends["records"])
        ]
        ends["questions"] = [
            q for q in ends["questions"] if q["頼った値"][0] not in changed_ends
        ] + [q for q in fresh_ends["questions"] if q["頼った値"][0] in changed_ends]
        recalculated.extend(sorted(changed_ends))
    length_rows = [row for rows in checked_lengths.values() for row in rows]
    area_rows = [row for value in checked_areas.values() for row in value["records"]]
    area_questions = [q for value in checked_areas.values() for q in value["questions"]]
    unresolved = {row["番号"] for row in [*length_rows, *area_rows, *ends["records"]]
                  if row["確かめ"] != "通った"}
    for question, findings in answers_to_check.items():
        if findings and not findings.intersection(unresolved):
            answered[question]["状態"] = "閉じた"
    asked_area = {q["頼った値"][0]: q for q in area_questions}
    questions = [*area_questions, *ends["questions"]]
    reads_by_finding = {row["頼った値"][-1]: row for row in reads}
    for number, items in read_questions.items():
        if q := asked_area.get(number):
            row = reads_by_finding[number]
            row["問いの番号"] = q["番号"]
            q["頼った値"].append(row["番号"])
        elif not any(item["番号"] in answered and answered[item["番号"]]["状態"] == "閉じた" for item in items):
            questions.extend(items)
    for row in length_rows:
        if row["確かめ"] != "通った" and row["番号"] in candidates and row["番号"] not in read_questions:
            inquiry = s9_checks.human_question(row, "I3", "寸法と通り芯の対応を確かめてください")
            row["問いの番号"] = inquiry["番号"]
            questions.append(inquiry)

    checked = {"9-1": length_rows, "9-2": area_rows, "9-2b": ends["records"], "9-3": reads}
    checks = [row for rows in checked.values() for row in rows]
    dimension_sources = [book[n] for job in lengths.values() for group in job[:3] for n in group]
    expected = {"9-1": [*spacing, *dimension_sources], "9-2": area_sources,
                "9-2b": end_sources, "9-3": candidates.values()}
    previous = _previous_results(sources, prior_records, previous_reviews)
    proofs, previous_questions, pending = s9_review.previous_stops(previous, book)
    questions.extend(previous_questions)
    for record in manual:
        proof = record.get("手拾いの証明") or {}
        if absent := [key for key in s0_intake.HAND_PICK_PROOF if not proof.get(key)]:
            proofs.append(s9_checks.make_check(
                f"S9-manual-{record['番号']}", "9-門", "手拾いの証明",
                {"上流がずれる": True, "不足した欄": absent}, "確定",
                "手拾いの証明を引き渡せない", [record], rules=("D50",), check="通った"))

    def measure_gate(inquiries, review=None):
        return s9_gate.exit_gate("検算", checks, expected=expected, questions=inquiries, review=review,
                                 verified_upstream=proofs, min_ratio=min_ratio, max_open=max_open,
                                 previous_pending=pending, manual=manual)

    # 同じ束で件数を測ってから審査へ渡す。審査後の束は元の番号から作り直す。
    interim = measure_gate(_bundle(questions, [dict(r) for r in checks]))
    facts = [fact for row in checks if (fact := s9_review.comparison(row))]
    prior_facts = defaultdict(list)
    for values in previous.values():
        for fact in values["検算"]:
            prior_facts[fact.get("行")].append(fact)
    table = s9_gate.build_check_table(checks)
    table["表"].extend(r for values in previous.values() for r in values["表"])
    request = s9_gate.review_request({**table, "検算": facts}, interim)
    request["前段の結果"] = previous
    computed = _index(checks)
    review = s9_gate.run_review(
        request, reviewer, verify=lambda point: s9_review.verify(point, computed, book, prior_facts),
    )
    checked["9-4"] = review["records"]
    queries = [*questions, *review["questions"]]
    for question, answer in s9_answers.answer_items(_question_groups(queries), answers, _bundle_number):
        if question["入力の型"] == "I6":
            accepted, _ = s9_answers.apply_answer(question, answer, book, {})
            if accepted:
                answered[question["番号"]] = accepted
                refused.pop(question["番号"], None)
            else:
                refused[question["番号"]] = s9_answers.refusal(question, answer)
    queries = [
        answered[q["番号"]] if q["番号"] in answered and (
            answered[q["番号"]]["状態"] != "閉じた" or q["入力の型"] == "I6"
        ) else {**q, "受けなかった答え": refused[q["番号"]]} if q["番号"] in refused and q["番号"] not in answered
        else q for q in queries
    ]
    bundled = _bundle(queries, [*checks, *review["records"], review["summary"]])
    shown_answers = {q["番号"] for q in s8_stage._question_items([{"questions": bundled}])}
    bundled.extend(q for number, q in answered.items() if number not in shown_answers and q["状態"] == "閉じた")
    final_gate = measure_gate(bundled, {**review, "questions": []})
    gate = final_gate["値"]
    gate["原因の記録"] = [*gate["漏れの記録"],
                          *(r["番号"] for r in [*proofs, *review["records"]] if _data(r).get("上流がずれる"))]
    management = gates.accept_management(
        gate, previous_gate, answers, records=[*book.values(), *checks, *proofs, *review["records"]],
        remeasure=remeasure,
    )
    if management:
        bundled.append(management)
        if gate["管理の問い"]:
            gate["管理の問い"] = management
    for row in review["records"]:
        value = _data(row)
        finding = (value.get("検算") or {}).get("記録")
        cause = computed.get(finding) or book.get(finding)
        source = (_first_source(cause, book) if cause and cause["段"] == "S9" else cause)
        if value.get("結果") == "食い違う" and source:
            routes.append({"段": source["段"], "手": source.get("手"), "根拠の記録": row["番号"],
                           "頼った値": [source["番号"], *row["頼った値"]]})

    route_book = {**book, **computed, **_index(review["records"])}
    for q in s8_stage._question_items([{"questions": bundled}]):
        if q["状態"] == "直す待ち" and (source := _first_source(q, route_book)):
            routes.append({"段": source["段"], "手": source.get("手"), "問いの番号": q["番号"],
                           "頼った値": [*q["頼った値"], *([q["答えの記録"]["番号"]] if "答えの記録" in q else [])]})

    counts = {"Q11": {"評価": len(reread_checks) + len(previous_routes), "呼び出し": sent},
              "Q12": {"評価": 1, "呼び出し": sum(a.get("送信回数", 1) for a in review["summary"]["AI の試行"])}}
    settled = gate["解消した件数"]
    gate.update({"決まった": settled["件数"], "全部": settled["対象件数"], "決まった割合": settled,
                 "不足した欄": dict(+missing), "質問の条件": counts, "審査": review["summary"]["状態"]})
    reasons = Counter(r["理由"] for r in [*checks, *review["records"]]
                      if r["状態"] != "確定" or r["値"].get("結果") == "食い違う")
    if review["summary"]["状態"] == "不明":
        reasons[review["summary"]["理由"]] += 1
    measurement = {
        "段": "S9", "門": gate["門"], "検算が通った": [gate["決まった"], gate["全部"]],
        "手ごとの数": gate["手ごとの数"], "解消または人へ": gate["解消または人へ"],
        "照合元を引き渡した件数": gate["照合元を引き渡した件数"],
        "黙って落ちる物": len(gate["手ごとの漏れ"]), "決まらない理由": dict(reasons),
        "不足した欄の件数": sum(missing.values()), "不足した欄": dict(+missing), "質問の条件": counts,
        "人への問い": sum(q["状態"] in s9_gate.OPEN_QUESTION_STATES for q in bundled),
        "手拾い": gate["手拾い"],
        "束ねる前の人への問い": sum(q["状態"] in s9_gate.OPEN_QUESTION_STATES for q in queries),
        "読み直しの候補": len(candidates), "流し直した検算": len(recalculated),
        "上流がずれる原因": gate["上流がずれる原因"],
        "後で詰める": gate["後で詰める"],
    }
    report_sources = [row for row in book.values() if row.get("対象") == "帳票の独立資料"]
    report_comparisons = s9_evidence.report_comparisons(report_sources)
    rows = [*generated, *report_summaries, *checks, *proofs, *report_sources, *report_comparisons,
            *review["records"], review["summary"], final_gate,
            *(q["答えの記録"] for q in answered.values())]
    return {
        "gate": gate, "records": [s0_intake.complete_record(r)[0] for r in rows], "questions": bundled,
        "手ごとの記録": checked, "審査": review["summary"], "戻す手": routes, "測定": measurement,
        "答えた問い": list(answered.values()), "差し替えた記録": list(replacements.values()), "流し直した検算": recalculated,
        "帳票の付録": match_result.get("帳票の付録", {}), "手拾いの記録": manual,
        "棚": match_result.get("棚", []),
        "帳票の段別測定": [*match_result.get("帳票の段別測定", ()), *gates.internal_report([final_gate])],
    }
