"""寸法と図の切り出しに使う保存記録の確かめ。"""

from collections import defaultdict

from shapely.geometry import LineString, box as rectangle

from . import s0_intake, s4_stage, s6_geometry
from .s9_checks import _number, make_check

REPORT_COMPARISON_COLUMNS = {"㎡": "型枠面積_㎡", "m³": "コンクリート体積_m³",
                             "㎡/m³": "面積対体積比"}


def report_comparisons(records):
    """前段で確認した別資料の数量を、帳票の区分・単位に結ぶ。"""
    groups = defaultdict(list)
    for row in records:
        if row.get("対象") != "帳票の独立資料" or row.get("状態") != "確定":
            continue
        value = row["値"]
        if (not isinstance(value, dict) or not value.get("区分") or not value.get("何")
                or value.get("単位") not in REPORT_COMPARISON_COLUMNS
                or not _number(value.get("数量")) or value["数量"] < 0
                or not row.get("根拠の位置", {}).get("頁")
                or not _number(value.get("許容差", 0)) or value.get("許容差", 0) < 0):
            continue
        key = value["区分"], value["単位"], value["何"], bool(value.get("読み直し用"))
        groups[key].append(row)
    for (category, unit, name, alternate), sources in groups.items():
        measured = {(r["値"]["数量"], r["値"].get("許容差", 0)) for r in sources}
        agrees = len(measured) == 1
        amount, tolerance = next(iter(measured)) if agrees else (None, None)
        yield make_check(
            f"S9-report-{sources[0]['番号']}", "9-4", "帳票の比較",
            {"検査": "帳票の比較", "区分": category, "単位": unit, "何": name,
             "照合値": amount, "読み直し用": alternate, "許容差": tolerance,
             "原因の段": min((r["段"] for r in sources), key=lambda n: int(n[1:]))},
            "確定" if agrees else "仮",
            "独立資料の数量を比較へ渡した" if agrees else "独立資料の値が食い違う",
            sources,
        )


def points(value, size):
    return (isinstance(value, (list, tuple)) and len(value) == size
            and all(isinstance(p, (list, tuple)) and len(p) == 2 and all(_number(v) for v in p) for p in value))


def bounds(value):
    return (isinstance(value, (list, tuple)) and len(value) == 4 and all(_number(v) for v in value)
            and value[0] <= value[2] and value[1] <= value[3])


def corners(box):
    x0, y0, x1, y1 = box
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def coordinates(drawing):
    scale = drawing.get("縮尺_mm_per_紙pt")
    basis = drawing.get("建物の座標")
    axes = basis.get("軸") if isinstance(basis, dict) else None
    if not isinstance(axes, dict):
        return None
    mappings = list(axes.values())
    if (_number(scale, positive=True) and axes.keys() == {"X", "Y"}
            and all(isinstance(m, dict) and m.get("向き") in (-1, 1)
                    and _number(m.get("ずらし_mm")) for m in mappings)
            and {m.get("図の向き") for m in mappings} == {"x", "y"}):
        return s4_stage._building_coordinates(drawing)
    return None


def marked_location(page, paper, drawing, confirmed):
    conversion = coordinates(drawing) if confirmed else None
    actual = s6_geometry.planar.box_of([conversion[0](p) for p in corners(paper)]) if conversion and bounds(paper) else None
    evidence = s0_intake.evidence_location(page, paper if bounds(paper) else None, bbox_mm=actual)
    if actual is None:
        evidence["実寸"] = "不明（図の確定した座標変換か寸法文字の紙面位置がない）"
    return evidence


def member_length(value, interval, book, scope, tolerance):
    """支えの面から通りまでの補正を、同じ図・階の確定した支えから求める。"""
    if not interval or not _number(value.get("内法の長さ_mm"), positive=True):
        return None, []
    faces, ends = value.get("支えの面_mm"), value.get("両端の支え")
    if not isinstance(faces, dict) or not isinstance(ends, dict):
        return None, []
    axis = interval[-3]
    direction = ("X", "Y").index(axis)
    entries = []
    for side in ("始端", "終端"):
        support = book.get(ends.get(side))
        face = faces.get(side)
        if not support or support["状態"] != "確定" or not points(face, 2):
            return None, []
        data = support["値"]
        if not isinstance(data, dict):
            return None, []
        center, offset = data.get("位置_mm"), data.get("片寄り_mm")
        name = (data.get("通り") or {}).get(axis)
        if scope(data) != interval[:3] or not points([center, offset], 2) or name not in interval[-2:]:
            return None, []
        # 梁端の面が同じ軸に垂直な場合だけ距離をこの軸へ投影できる。
        if abs(face[0][direction] - face[1][direction]) > tolerance:
            return None, []
        edge = (face[0][direction] + face[1][direction]) / 2
        entries.append((name, center[direction] - offset[direction], edge, support["番号"]))
    (left_name, left_grid, left_edge, left_ref), (right_name, right_grid, right_edge, right_ref) = entries
    delta = right_edge - left_edge
    clear = value["内法の長さ_mm"]
    if (left_name == right_name or left_ref == right_ref or abs(abs(delta) - clear) > tolerance
            or not delta or (right_grid - left_grid) / delta <= 0):
        return None, []
    length = clear + (abs(right_grid - left_grid) - abs(delta))
    return (length, [left_ref, right_ref]) if _number(length, positive=True) else (None, [])


def outer_dimensions(outline, dimensions, tolerance):
    """開いた外周の両端に対応する、伏図で読んだ独立した外寸を二方向から取る。"""
    if not outline:
        return None
    value = outline["値"]
    edges = value.get("閉じない辺_mm") or ()
    if not edges or not all(points(edge, 2) for edge in edges):
        return None
    box = s6_geometry.planar.box_of([p for edge in edges for p in edge])
    selected = []
    for i, axis in enumerate(("X", "Y")):
        candidates = []
        for row in dimensions:
            dim = row["値"]
            ends = dim.get("端_mm")
            if (row["状態"] not in ("確定", "仮") or dim.get("軸") != axis
                    or not _number(dim.get("寸法_mm"), positive=True) or not points(ends, 2)):
                continue
            along = sorted(p[i] for p in ends)
            across = [p[1 - i] for p in ends]
            if (along[1] > along[0] and abs(along[0] - box[i]) <= tolerance
                    and abs(along[1] - box[i + 2]) <= tolerance
                    and abs(across[0] - across[1]) <= tolerance
                    and (max(across) <= box[1 - i] or min(across) >= box[3 - i])):
                candidates.append(row)
        amounts = {row["値"]["寸法_mm"] for row in candidates}
        if len(amounts) != 1:
            return None
        selected.append((next(iter(amounts)), candidates))
    return make_check(f"{outline['番号']}-S9-outer", "9-2", "伏図の外周二方向の寸法",
                      {"外周の寸法_mm": [value for value, _ in selected]}, "仮",
                      "伏図の外周に対応する二方向の寸法文字", [row for _, rows in selected for row in rows])


def area_crops(result, outline, regions, drawing, figure):
    conversion = coordinates(drawing)
    records = {row["番号"]: row for row in result["records"]}
    questions = {q["頼った値"][0]: q for q in result["questions"]}
    for question in result["questions"]:
        finding = records[question["頼った値"][0]]
        value = finding["値"]
        source = outline or next(iter(regions), None)
        page = (source or {}).get("根拠の位置", {}).get("頁")
        native = [
            {"記録": region["番号"], "問い": region.get("問いの番号"), "辺_紙pt": gap["辺_紙pt"],
             "原線": gap["原線"]}
            for region in regions if region["番号"] in question["頼った値"]
            for gap in region["値"].get("閉じる原線の候補", ())
            if region.get("問いの番号") and gap.get("原線") and points(gap.get("辺_紙pt"), 2)
        ]
        if native and figure and page and conversion and bounds(drawing.get("図の範囲_紙pt")):
            question["原線で閉じる候補"] = native
            question["見せる図"] = [{"図": figure, "頁": page, "bbox_紙pt": drawing["図の範囲_紙pt"],
                               "線の候補_紙pt": [item["辺_紙pt"] for item in native]}]
            continue
        related = value["面積の差が大きい所"] if value["検査"] == "面積の和" else [finding["番号"]]
        shown = []
        if figure and page and conversion:
            for number in related:
                location = records[number]["値"].get("範囲_mm")
                if not bounds(location):
                    continue
                paper = s6_geometry.planar.box_of([conversion[1](p) for p in corners(location)])
                figure_box = drawing.get("図の範囲_紙pt") or drawing.get("範囲_紙pt")
                if bounds(figure_box):
                    paper = [max(paper[0], figure_box[0]), max(paper[1], figure_box[1]),
                             min(paper[2], figure_box[2]), min(paper[3], figure_box[3])]
                if paper[0] < paper[2] and paper[1] < paper[3]:
                    crop = {"図": figure, "頁": page, "bbox_紙pt": paper}
                    lines = []
                    for segment in questions.get(number, {}).get("差の線_mm", ()):
                        line = LineString([conversion[1](p) for p in segment]).intersection(rectangle(*paper))
                        lines.extend(list(part.coords) for part in s6_geometry.parts(line, "LineString"))
                    if lines:
                        crop["線の候補_紙pt"] = lines
                    shown.append((location, crop))
        if shown:
            location, first = shown[0]
            question["範囲_mm"] = location
            question["差分の切り出し"] = {key: first[key] for key in ("図", "頁", "bbox_紙pt")}
            question["見せる図"] = [crop for _, crop in shown]
        else:
            question["切り出せない理由"] = "差の位置または図の確定した座標変換を特定できない"
            question["問い"] = "図の上で、差のある区画または建物の外形を指してください"
            paper = (source or {}).get("根拠の位置", {}).get("紙の上の位置") or {}
            scope = drawing.get("図の範囲_紙pt") or paper.get("bbox_pt")
            if figure and page and bounds(scope):
                question["見せる図"] = [{"図": figure, "頁": page, "bbox_紙pt": scope}]
    for q in result["questions"]:
        q.pop("差の線_mm", None)
    return result


def report_counts_from_lines(lines):
    by_member = defaultdict(list)
    for row in lines:
        value = row["値"]
        if isinstance(value, dict) and isinstance(value.get("部材の番号"), str):
            by_member[value["部材の番号"]].append(row)
    result = []
    for member, rows in by_member.items():
        unique = {row["番号"]: row for row in rows}
        consistent = all(row == unique[row["番号"]] for row in rows)
        rows = list(unique.values())
        count = sum(row["値"].get("区分") == "小口" for row in rows)
        covers_member = any(row["値"].get("掲載行を確認") is True for row in rows)
        confirmed = consistent and covers_member and all(
            row["状態"] == "確定" and isinstance(row["値"].get("区分"), str) for row in rows
        )
        result.append(make_check(f"{member}-S9-report", "9-2b", "帳票の掲載行の小口",
                                 {"部材の番号": member, "小口の件数": count if confirmed else None},
                                 "確定" if confirmed else "不明", "帳票の掲載行から数えた小口", rows))
    return result


def recheck_report_open_ends(saved_checks, lines):
    """保存した辺の検算を、製品計算から帳票に載る小口で確かめ直す。"""
    reported = {row["値"]["部材の番号"]: row for row in report_counts_from_lines(lines)}
    for row in saved_checks:
        value = row["値"]
        if not isinstance(value, dict) or value.get("検査") != "小口の件数":
            continue
        report = reported.get(value.get("部材の番号"))
        actual = report["値"]["小口の件数"] if report else None
        expected = value.get("小口の件数")
        difference = expected - actual if type(expected) is int and actual is not None else None
        state, check, reason = (
            ("不明", "未", "辺の接触または帳票側の件数を特定できない") if difference is None
            else ("仮", "通らない", "部材と帳票の小口の件数が合わない") if difference
            else ("確定", "通った", "部材と帳票の小口の件数が合う")
        )
        yield make_check(
            f"{row['番号']}-S11", "9-2b", row["対象"],
            {**value, "帳票の件数": actual, "不足の件数": max(difference, 0) if difference is not None else None,
             "余分の件数": max(-difference, 0) if difference is not None else None},
            state, reason, [row],
            refs=report["頼った値"] if report else (), rules=("D36",), check=check,
        )
