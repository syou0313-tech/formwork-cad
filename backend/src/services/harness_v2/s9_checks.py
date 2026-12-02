"""S9 の寸法・区画・小口を、根拠のある記録同士で検算する。"""

from collections import defaultdict
from math import fsum, isfinite

from shapely.geometry import Polygon
from shapely.ops import unary_union
from shapely.strtree import STRtree

from . import gates, s0_intake

DIMENSION_TOL_MM = 20
AREA_TOL_PCT = 0.5
AREA_TOL_M2 = 0.1
MM2_PER_M2 = 1_000_000


def make_check(number, step, target, value, state, reason, rows=(), *,
               check="未", rules=(), source="検算", refs=(), question=None):
    rows = list(rows)
    position = rows[0]["根拠の位置"] if rows else s0_intake.evidence_location("集計")
    dependencies = dict.fromkeys([*(row["番号"] for row in rows), *refs])
    record = s0_intake.make_record(
        number, target, value, state, source, ("D16", "D73", *rules), reason,
        page=position["頁"], depends=dependencies, question=question, check=check,
    )
    return {**record, "段": "S9", "手": step, "根拠の位置": dict(position)}


def human_question(record, form, ask, *, choices=(), evidence=()):
    """打ち込む場所へ渡す、範囲と根拠つきの問い。"""
    options = {"I2": [], "I3": [*choices, "どれでもない"], "I6": list(gates.I6_CHOICES)}[form]
    answer = {"I2": {"指す物": ["線", "点"]},
              "I3": {"選んだ": options, "文字": "どれでもない時は I4"},
              "I6": {"選んだ": options, "理由": "空は受けない"}}[form]
    result = s0_intake.question(f"Q-{record['番号']}", "確認", record["対象"], ask, record["理由"],
                                options, record["対象"])
    result.update({"段": "S9", "手": record["手"], "入力の型": form, "受ける形": answer,
                   "頼った値": [record["番号"], *record["頼った値"]],
                   "見せる図": [item["根拠の位置"] for item in evidence] or [record["根拠の位置"]]})
    return result


def _number(value, *, positive=False):
    return type(value) in (int, float) and isfinite(value) and (not positive or value > 0)


def _value(row):
    return row["値"] if isinstance(row["値"], dict) else {}


def _length_sum(rows, length):
    values = [length(_value(row)) if row["状態"] in ("確定", "仮") else None for row in rows]
    return fsum(values) if values and all(_number(v, positive=True) for v in values) else None


def _grid_length(value):
    return value.get("値") if value.get("単位") == "mm" else value.get("通り芯間_mm")


def compare_dimensions(number, spans, dimensions, members, *, tolerance_mm=DIMENSION_TOL_MM):
    """9-1。同じ起終点・方向に揃えた二つの長さの列を、独立して通り芯間と比べる。

    spans は 2-4 の記録。members では比較用の長さ_mm を優先し、指定が無ければ
    既存の内法の長さ_mm を使う。内法を入れる場合も支えの幅を含む同じ区間に揃えて渡す。
    """
    if not _number(tolerance_mm) or tolerance_mm < 0:
        raise ValueError("寸法で許す差には 0 以上の mm を指定する")
    spans = list(spans)
    grid = _length_sum(spans, _grid_length) if all(r["状態"] == "確定" for r in spans) else None
    checks = []
    for suffix, label, inputs, length in (
        ("dimensions", "寸法の和", dimensions, lambda v: v.get("寸法_mm")),
        ("members", "部材の長さの和", members, lambda v: v.get("比較用の長さ_mm", v.get("内法の長さ_mm"))),
    ):
        inputs = list(inputs)
        observed = _length_sum(inputs, length)
        difference = observed - grid if observed is not None and grid is not None else None
        if difference is None:
            state, checked, reason = "不明", "未", "比較する通り芯間または長さが揃わない"
        elif abs(difference) > tolerance_mm:
            state, checked, reason = "仮", "通らない", "通り芯間との差が許す差を超えた"
        elif any(r["状態"] != "確定" for r in inputs):
            state, checked, reason = "仮", "通った", "差は許す差の中だが仮の長さを含む"
        else:
            state, checked, reason = "確定", "通った", "通り芯間との差は許す差の中"
        value = {"検査": label, "通り芯間_mm": grid, "読んだ長さの和_mm": observed, "差_mm": difference,
                 "許す差_mm": tolerance_mm, "戻す手": None if checked == "通った" else "9-3"}
        check = make_check(f"{number}-{suffix}", "9-1", label, value, state, reason,
                           [*spans, *inputs], check=checked)
        check["照合先の記録"] = [row["番号"] for row in spans]
        checks.append(check)
    return checks


def _ring(points):
    return (isinstance(points, (list, tuple)) and len(points) >= 4
            and all(isinstance(p, (list, tuple)) and len(p) == 2 and all(_number(c) for c in p) for p in points)
            and tuple(points[0]) == tuple(points[-1]))


def _polygon(row):
    value = _value(row)
    exterior, holes = value.get("輪郭_mm"), value.get("穴_mm", [])
    if not _ring(exterior) or not isinstance(holes, (list, tuple)) or not all(_ring(h) for h in holes):
        return None
    polygon = Polygon(exterior, holes)
    return polygon if polygon.is_valid and isfinite(polygon.area) and polygon.area > 0 else None


def _polygons(geometry):
    if geometry.geom_type == "Polygon" and not geometry.is_empty:
        yield geometry
    elif hasattr(geometry, "geoms"):
        for part in geometry.geoms:
            yield from _polygons(part)


def compare_areas(number, regions, outline, *, outer_dimensions=None, reread_failed=(),
                  area_tol_pct=AREA_TOL_PCT, area_tol_m2=AREA_TOL_M2):
    """9-2。階ごとに閉じ、重なり、すき間、面積の差を独立に調べる。

    外周寸法の積は面積だけの代用とし、形状・外縁の検算は不明のまま残す。
    """
    if any(not _number(v) or v < 0 for v in (area_tol_pct, area_tol_m2)):
        raise ValueError("面積で許す差には 0 以上の % と m² を指定する")
    regions = sorted(regions, key=lambda row: row["番号"])
    area_rows = [outline] if outline else []
    perimeter = _polygon(outline) if outline and outline["状態"] in ("確定", "仮") else None
    usable, polygons, records, questions = [], [], [], []
    reread_failed = set(reread_failed)

    def add(suffix, kind, reason, dependencies, *, region_rows=(), area=None, location=None,
            state="仮", checked="通らない", ask=False, data=None, geometry=None):
        number_for_check = f"{number}-{suffix}"
        ask = ask or (checked != "通った" and number_for_check in reread_failed)
        value = {"検査": kind, "差_mm2": area, "範囲_mm": list(location) if location else None,
                 "区画": [row["番号"] for row in region_rows],
                 "戻す手": "9-3" if checked != "通った" and not ask else None, **(data or {})}
        row = make_check(number_for_check, "9-2", kind, value, state, reason, dependencies,
                         rules=("D52",), check=checked)
        if dependencies and area_rows:
            row["照合先の記録"] = [item["番号"] for item in area_rows]
        if ask:
            q = human_question(row, "I2", "図の区画または建物の外形を指してください", evidence=dependencies)
            q.update({"差_mm2": area, "範囲_mm": value["範囲_mm"]})
            if geometry is not None:
                q["差の線_mm"] = [
                    [a, b] for part in _polygons(geometry) for ring in (part.exterior, *part.interiors)
                    for a, b in zip(ring.coords, list(ring.coords)[1:])
                ]
            row["問いの番号"] = q["番号"]
            questions.append(q)
        records.append(row)

    if perimeter is None:
        dimensions = _value(outer_dimensions).get("外周の寸法_mm") if outer_dimensions else None
        if (outer_dimensions and outer_dimensions["状態"] in ("確定", "仮")
                and isinstance(dimensions, (tuple, list)) and len(dimensions) == 2
                and all(_number(v, positive=True) for v in dimensions)):
            area_rows.append(outer_dimensions)
            outline_mm2 = dimensions[0] * dimensions[1]
        else:
            if outer_dimensions:
                area_rows.append(outer_dimensions)
            outline_mm2 = None
        add("outline", "外形の閉じ", "外形が不明か閉じておらず、外縁のすき間を確かめられない",
            area_rows, state="不明", checked="未", ask=outline_mm2 is None)
    else:
        outline_mm2 = perimeter.area

    for region in regions:
        polygon = _polygon(region) if region["状態"] in ("確定", "仮") else None
        if polygon is None:
            add(f"ring-{region['番号']}", "閉じ", "区画の輪郭が不明、または閉じた有効な区画にならない",
                [region], region_rows=[region], location=region["根拠の位置"].get("bbox_mm"),
                state="不明", checked="通らない" if region["状態"] == "確定" else "未")
        else:
            usable.append(region)
            polygons.append(polygon)

    if polygons:
        index = STRtree(polygons)
        for i, polygon in enumerate(polygons):
            for j in sorted(index.query(polygon, predicate="intersects")):
                if j <= i:
                    continue
                overlap = polygon.intersection(polygons[j])
                if overlap.area > 0:
                    pair = [usable[i], usable[j]]
                    add(f"overlap-{i + 1}-{j + 1}", "重なり", "二つの区画が面積をもって重なる",
                        [*area_rows, *pair], region_rows=pair, area=overlap.area,
                        location=overlap.bounds, geometry=overlap)
            if perimeter is not None:
                overhang = polygon.difference(perimeter)
                if overhang.area > 0:
                    add(f"outside-{usable[i]['番号']}", "外形の外", "区画の一部が外形の外にある",
                        [*area_rows, usable[i]], region_rows=[usable[i]], area=overhang.area,
                        location=overhang.bounds, geometry=overhang)
        if perimeter is not None:
            uncovered = perimeter.difference(unary_union(polygons))
            gaps = sorted(_polygons(uncovered), key=lambda p: (-p.area, p.bounds))
            for i, gap in enumerate(gaps, 1):
                neighbors = [usable[j] for j in sorted(index.query(gap, predicate="intersects"))
                             if gap.boundary.intersection(polygons[j].boundary).length > 0]
                add(f"gap-{i}", "すき間", "外形の内側に区画で覆われない場所がある",
                    [*area_rows, *neighbors], region_rows=neighbors, area=gap.area,
                    location=gap.bounds, geometry=gap)
    elif perimeter is not None:
        add("gap-1", "すき間", "外形を覆う有効な区画が無い", [*area_rows, *regions],
            area=outline_mm2, location=perimeter.bounds, geometry=perimeter)

    area_sum_mm2 = fsum(p.area for p in polygons) if polygons else None
    tolerance_mm2 = (max(outline_mm2 * area_tol_pct / 100, area_tol_m2 * MM2_PER_M2)
                     if outline_mm2 is not None else None)
    difference_mm2 = (area_sum_mm2 - outline_mm2 if (area_sum_mm2 is not None and len(usable) == len(regions)
                                                   and outline_mm2 is not None) else None)
    if difference_mm2 is None:
        state, checked, reason = "不明", "未", "区画か外形の面積が揃わず、面積の和の差は不明"
    elif abs(difference_mm2) > tolerance_mm2:
        state, checked, reason = "仮", "通らない", "外形と区画の面積の和の差が許す差を超えた"
    elif perimeter is None or any(row["状態"] != "確定" for row in [*area_rows, *regions]):
        state, checked, reason = "仮", "通った", "差は許す差の中だが外形または区画に仮の値がある"
    else:
        state, checked, reason = "確定", "通った", "外形と区画の面積の和の差は許す差の中"
    records.sort(key=_area_order)
    add("area", "面積の和", reason, [*area_rows, *regions], region_rows=regions,
        area=difference_mm2,
        state=state, checked=checked, location=perimeter.bounds if perimeter is not None else None,
        data={"外形の面積_mm2": outline_mm2, "外形を確かめた": perimeter is not None and outline["状態"] == "確定",
              "読めた区画の面積の和_mm2": area_sum_mm2,
              "許す差_mm2": tolerance_mm2,
              "面積の差が大きい所": [r["番号"] for r in records if r["値"]["差_mm2"] is not None]})
    by_number = {q["番号"]: q for q in questions}
    return {"records": records, "questions": [by_number[r["問いの番号"]] for r in records if r["問いの番号"]]}


def _area_order(row):
    difference = row["値"]["差_mm2"]
    return (row["確かめ"] == "通った", difference is None, -abs(difference or 0), row["番号"])


OPEN_ENDS = ("小口", "小口（何にも接しない）")


def compare_open_ends(members, report_counts):
    """9-2b。部材ごとの小口の数を照合し、帳票だけにある部材や不明な辺も残す。"""
    reported = defaultdict(list)
    for row in report_counts:
        reported[_value(row).get("部材の番号") or row["番号"]].append(row)
    by_member = defaultdict(list)
    for row in members:
        by_member[row["番号"]].append(row)
    records, questions = [], []
    for number in sorted(by_member.keys() | reported.keys()):
        matches = by_member.get(number, [])
        member = matches[0] if len(matches) == 1 else None
        entries = reported.get(number, [])
        edges = member.get("辺ごとの接する物") if member else None
        small = [edge for edge in edges or [] if edge.get("接する物") in OPEN_ENDS]
        unknown = [edge for edge in edges or [] if not edge.get("辺") or not edge.get("接する物")
                   or edge["接する物"] == "不明"]
        expected = len(small) if edges and not unknown and member["状態"] in ("確定", "仮") else None
        actual = (_value(entries[0]).get("小口の件数") if len(entries) == 1
                  and entries[0]["状態"] in ("確定", "仮") else None)
        if type(actual) is not int or actual < 0:
            actual = None
        certain = (member is not None and member["状態"] == "確定" and len(entries) == 1
                   and entries[0]["状態"] == "確定")
        difference = expected - actual if expected is not None and actual is not None else None
        if difference is None:
            state, checked, reason = "不明", "未", "辺の接触または帳票側の件数を特定できない"
        elif difference:
            state, checked, reason = "仮", "通らない", "部材の小口と帳票の小口の件数が合わない"
        elif not certain:
            state, checked, reason = "仮", "通った", "件数は合うが仮の記録を含む"
        else:
            state, checked, reason = "確定", "通った", "部材と帳票の小口の件数が合う"
        value = {"検査": "小口の件数", "部材の番号": number, "小口の件数": expected,
                 "帳票の件数": actual, "小口の辺": small, "不明の辺": unknown,
                 "部材の記録の件数": len(matches), "帳票の記録の件数": len(entries),
                 "不足の件数": max(difference, 0) if difference is not None else None,
                 "余分の件数": max(-difference, 0) if difference is not None else None}
        if len(matches) > 1:
            value["確認する接触"] = [row["辺ごとの接する物"] for row in matches]
        refs = matches + entries
        row = make_check(f"S9-ends-{number}", "9-2b", f"{number} の小口", value,
                         state, reason, refs, rules=("D36",), check=checked)
        row["照合先の記録"] = [entry["番号"] for entry in entries]
        if checked != "通った":
            q = human_question(row, "I3", "小口と接する辺を確かめてください",
                               choices=["小口", "部材に接する", "地盤に接する"], evidence=refs)
            q["確かめる辺"] = unknown or small
            row["問いの番号"] = q["番号"]
            questions.append(q)
        records.append(row)
    return {"records": records, "questions": questions}
