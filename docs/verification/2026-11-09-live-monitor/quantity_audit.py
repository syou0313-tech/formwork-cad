"""Offline quantity audit. Standard library only; no product imports or DB access.

Input: {"members": [...], "reasons": [...], "stable_calculation_state": bool,
        "complete_project_snapshot": bool, "summary": optional {...}}
Geometry checks require geometry_kind="axis_aligned_box" (verified by caller).
Missing values, locks, unsupported geometry and connected members remain unchecked.
This validates arithmetic conditional on supplied inputs, not drawing recognition.
Do not put customer snapshots in this repository; use stdin or a private path.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import json
from pathlib import Path
import re
import sys

D = Decimal
B_TYPES = {"COL", "GIR", "BEM", "WAL", "SLB", "SLA", "FND", "FGB", "PAR", "HRW", "DOM"}
AREA_TYPES = {"COL", "GIR", "BEM", "WAL", "SLB", "SLA", "FND", "FGB", "DOM"}
PART_ORDER = {"FND": 1, "FGB": 2, "COL": 3, "GIR": 4, "BEM": 5, "SLB": 6, "SLA": 6, "DOM": 6, "WAL": 7}


def dec(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        result = D(str(value))
        return result if result.is_finite() else None
    except (ValueError, TypeError, InvalidOperation):
        return None


def rounded(value, places):
    return value.quantize(D(1).scaleb(-places), rounding=ROUND_HALF_UP)


def adopted(member):
    if member.get("area_source") == "excluded" or member.get("calculation_status") == "excluded":
        return None, "excluded"
    if member.get("is_locked"):
        return dec(member.get("formwork_area")), "locked"
    if member.get("type") in B_TYPES and dec(member.get("formwork_area_sfcgal")) is not None:
        return dec(member["formwork_area_sfcgal"]), "geometry_b"
    return dec(member.get("formwork_area")), "estimation_a"


def bounds(member):
    if member.get("geometry_kind") != "axis_aligned_box":
        return None
    dims = [dec(member.get(key)) for key in ("width", "depth", "height")]
    centers = [dec(member.get(key)) for key in ("pos_x", "pos_y", "pos_z")]
    if any(value is None for value in dims + centers) or any(value <= 0 for value in dims):
        return None
    return tuple((c - n / 2, c + n / 2) for c, n in zip(centers, dims))


def potentially_touches(a, b):
    # Conservative 2 mm band. Ambiguous near contacts are not declared isolated.
    return all(max(x0, y0) <= min(x1, y1) + D("0.002")
               for (x0, x1), (y0, y1) in zip(a, b))


def outline_box(member):
    """Recognize an actual four-corner axis rectangle; never replace an outline by its envelope."""
    raw = member.get("geometry_wkt")
    if not isinstance(raw, str):
        return None
    match = re.fullmatch(r"POLYGON\s*\(\(([^()]*)\)\)", raw.strip(), re.IGNORECASE)
    if not match:
        return None
    try:
        points = [tuple(D(n) for n in entry.strip().split()) for entry in match[1].split(",")]
        if len(points) != 5 or points[0] != points[-1] or any(len(p) != 2 for p in points):
            return None
        xs, ys = sorted({p[0] for p in points}), sorted({p[1] for p in points})
        if len(xs) != 2 or len(ys) != 2 or set(points) != {(x, y) for x in xs for y in ys}:
            return None
        if any(a[0] != b[0] and a[1] != b[1] for a, b in zip(points, points[1:])):
            return None
        w, d, h, z = (dec(member.get(k)) for k in ("width", "depth", "height", "pos_z"))
        if any(v is None for v in (w, d, h, z)) or min(w, d, h) <= 0:
            return None
        if abs(xs[1] - xs[0] - w) > D("0.0000001") or abs(ys[1] - ys[0] - d) > D("0.0000001"):
            return None
        # Current box generation has a half-millimetre coordinate grid. Only
        # accept coordinates already on it within binary rendering noise.
        values = [xs[0], xs[1], ys[0], ys[1], z - h / 2, z + h / 2]
        cleaned = []
        for value in values:
            point = (value / D("0.0005")).quantize(D(1), rounding=ROUND_HALF_UP) * D("0.0005")
            if abs(value - point) > D("0.0000001"):
                return None
            cleaned.append(point)
        return tuple((cleaned[i], cleaned[i + 1]) for i in (0, 2, 4))
    except (InvalidOperation, ValueError, TypeError):
        return None


def rectangle_union_area(rectangles):
    if not rectangles:
        return D(0)
    xs = sorted({v for rectangle in rectangles for v in rectangle[0]})
    result = D(0)
    for x0, x1 in zip(xs, xs[1:]):
        intervals = sorted(r[1] for r in rectangles if r[0][0] <= x0 and x1 <= r[0][1])
        if not intervals:
            continue
        lo, hi = intervals[0]
        length = D(0)
        for y0, y1 in intervals[1:]:
            if y0 > hi:
                length += hi - lo
                lo, hi = y0, y1
            else:
                hi = max(hi, y1)
        result += (x1 - x0) * (length + hi - lo)
    return result


def box_union_volume(boxes):
    """Independent z-layer and x-interval integration of a box union."""
    if not boxes:
        return D(0)
    zs = sorted({v for shape in boxes for v in shape[2]})
    result = D(0)
    for z0, z1 in zip(zs, zs[1:]):
        rectangles = [shape[:2] for shape in boxes if shape[2][0] <= z0 and z1 <= shape[2][1]]
        result += rectangle_union_area(rectangles) * (z1 - z0)
    return result


def earlier_part(first, second, first_box=None, second_box=None):
    a, b = first.get("type"), second.get("type")
    if a not in PART_ORDER or b not in PART_ORDER:
        return None
    if b in {"SLB", "SLA", "DOM"} and a == "COL":
        return False
    if PART_ORDER[a] < PART_ORDER[b]:
        return True
    if a == b and a in {"FGB", "GIR", "BEM"}:
        if first_box is None or second_box is None:
            return None
        def order(member, shape):
            return (0 if shape[0][1] - shape[0][0] >= shape[1][1] - shape[1][0] else 1,
                    shape[1][0], shape[0][0], str(member.get("id")))
        return order(first, first_box) < order(second, second_box)
    return False


def audit_axis_box_volumes(snapshot):
    """Independent before-opening remainder, not an original-drawing truth claim."""
    if snapshot.get("complete_project_snapshot") is not True:
        return {"checked_count": 0, "reason": "complete_project_snapshot=true が必要"}
    members = [m for m in snapshot.get("members", []) if not m.get("is_deleted")]
    valid = [m for m in members if all(dec(m.get(k)) is not None and dec(m[k]) > 0 for k in ("width", "depth", "height"))]
    shapes = {str(m.get("id")): outline_box(m) for m in valid}
    proofs = {}
    for reason in sorted(snapshot.get("reasons", []), key=lambda r: (str(r.get("created_at", "")), str(r.get("id", "")))):
        if reason.get("calculation_type") == "geometry_volume_before_openings":
            proofs[str(reason.get("member_id"))] = reason.get("input_values") or {}
    rows, unchecked = [], []
    for member in valid:
        mid = str(member.get("id")); shape = shapes[mid]
        if shape is None or member.get("type") not in PART_ORDER or member.get("floor_id") is None:
            unchecked.append({"member_id": mid, "reason": "平面矩形・高さ・配置・部材区分を確認できない"})
            continue
        if member.get("is_locked") or member.get("is_locked_by_approval"):
            unchecked.append({"member_id": mid, "reason": "ロックの保存値は再解釈しない"})
            continue
        cuts, ambiguous = [], False
        for other in valid:
            if other is member or other.get("floor_id") != member.get("floor_id"):
                continue
            cut = shapes[str(other.get("id"))]
            earlier = earlier_part(other, member, cut, shape)
            if earlier is False:
                continue
            if earlier is None or cut is None:
                ambiguous = True
                break
            clipped = tuple((max(a0, b0), min(a1, b1)) for (a0, a1), (b0, b1) in zip(shape, cut))
            if all(hi > lo for lo, hi in clipped):
                cuts.append(clipped)
        if ambiguous:
            unchecked.append({"member_id": mid, "reason": "先側の部材形状または同種梁の順序を確認できない"})
            continue
        gross = (shape[0][1] - shape[0][0]) * (shape[1][1] - shape[1][0]) * (shape[2][1] - shape[2][0])
        remaining = gross - box_union_volume(cuts)
        proof = proofs.get(mid, {})
        recorded = dec(proof.get("remaining_volume_before_openings_exact_m3"))
        if recorded is None:
            recorded = dec(proof.get("remaining_volume_before_openings_m3"))
        saved = dec(member.get("concrete_volume"))
        rows.append({"member_id": mid, "independent_gross_m3": str(gross), "independent_remaining_m3": str(rounded(remaining, 3)),
                     "recorded_remainder_matches": None if recorded is None else rounded(remaining, 3) == rounded(recorded, 3),
                     "saved_volume_matches": None if saved is None or snapshot.get("openings") else rounded(remaining, 3) == rounded(saved, 3)})
    return {"checked_count": len(rows), "remainder_match_count": sum(r["recorded_remainder_matches"] is True for r in rows),
            "remainder_mismatch_count": sum(r["recorded_remainder_matches"] is False for r in rows),
            "saved_volume_unknown_count": sum(r["saved_volume_matches"] is None for r in rows),
            "invalid_input_unchecked_count": len(members) - len(valid), "unchecked_members": unchecked, "members": rows,
            "limitation": "現在の保存平面と入力高さからの独立矩形差分。原図の読取値の正解や未入力の部材は保証しない"}


def standalone_expected(member, all_members, complete):
    if member.get("is_locked") or member.get("is_locked_by_approval"):
        return None, "人手・承認ロックの数量は再解釈しない"
    if member.get("type") not in B_TYPES:
        return None, "この独立式の対象外の部材種別"
    if not complete or member.get("floor_id") is None:
        return None, "同一階の部材を含む完全なスナップショットが必要"
    target = bounds(member)
    if target is None:
        return None, "矩形・無回転の立体と寸法・配置の確認が必要"
    if member.get("openings") or member.get("opening_count"):
        return None, "開口の位置と控除を別途照合する必要がある"
    props = member.get("properties") or {}
    if any(props.get(key) not in (None, 0, "", "0") for key in ("slope_rise", "slope_run", "slope_faces")):
        return None, "勾配またはハンチの入力は別途照合が必要"
    for other in all_members:
        if other is member or other.get("is_deleted") or other.get("floor_id") != member.get("floor_id"):
            continue
        neighbor = bounds(other)
        if neighbor is None:
            return None, "同一階の他部材の範囲を確認できない"
        if potentially_touches(target, neighbor):
            return None, "接続・重なり・近接があり面と体積の差分検算が必要"
    w, d, h = (dec(member[key]) for key in ("width", "depth", "height"))
    tp = member["type"]
    area = None
    if tp in {"COL", "FND", "WAL", "FGB", "DOM"}:
        area = 2 * (w + d) * h
        if tp == "FGB" and member.get("bottom_face_policy") == "include":
            area += w * d
    elif tp in {"GIR", "BEM"}:
        area = 2 * (w + d) * h + w * d
    elif tp in {"SLB", "SLA"}:
        area = D(0) if member.get("bottom_face_policy") == "exclude" else w * d
    return {"area": rounded(area, 2) if area is not None else None,
            "volume": rounded(w * d * h, 3)}, None


def audit(snapshot):
    members = [m for m in snapshot.get("members", []) if not m.get("is_deleted")]
    stable = snapshot.get("stable_calculation_state") is True
    latest = {}
    for reason in sorted(snapshot.get("reasons", []), key=lambda r: (str(r.get("created_at", "")), str(r.get("id", "")))):
        latest[(str(reason.get("member_id")), reason.get("calculation_type"))] = reason
    findings, per_member = [], []
    sums = defaultdict(lambda: {"area": D(0), "volume": D(0), "unknown_area": 0, "unknown_volume": 0})

    def compare(mid, kind, actual, expected):
        if actual is None or expected is None:
            return
        if actual != expected:
            findings.append({"member_id": mid, "kind": kind, "actual": str(actual), "expected": str(expected),
                             "status": "mismatch" if stable else "再計算中の可能性・安定後に再確認"})

    for member in members:
        mid, tp = str(member.get("id")), member.get("type", "UNKNOWN")
        area, source = adopted(member)
        volume = None if source == "excluded" else dec(member.get("concrete_volume"))
        group = sums[tp]
        for key, value, places in (("area", area, 2), ("volume", volume, 3)):
            if value is None:
                group["unknown_" + key] += 1
            else:
                group[key] += rounded(value, places)
        item = {"member_id": mid, "type": tp, "source": source, "input_confirmed": member.get("is_confirmed") is True}
        if source == "excluded":
            item["geometry_check"] = "計算対象外・0として正解扱いしない"
            per_member.append(item)
            continue
        family = "formwork_b" if source == "geometry_b" else "formwork"
        reason = latest.get((mid, family))
        if not member.get("is_locked") and not member.get("is_locked_by_approval"):
            if reason is None:
                item["reason_check"] = "保存根拠なし"
            else:
                value = dec(reason.get("output_value"))
                compare(mid, "保存面積と対応する計算根拠の一致", rounded(area, 2) if area is not None else None,
                        rounded(value, 2) if value is not None else None)
                basis = (reason.get("input_values") or {}).get("concrete_volume_basis")
                if isinstance(basis, dict) and not basis.get("error"):
                    fields = [dec(basis.get(k)) for k in ("gross_volume_m3", "member_overlap_deduction_m3", "standard_opening_deduction_m3", "adopted_volume_m3")]
                    if all(v is not None for v in fields):
                        gross, contact, opening, result = fields
                        if abs(gross - contact - opening - result) > D("0.0000001"):
                            findings.append({"member_id": mid, "kind": "体積の根拠内算術不一致", "status": "mismatch" if stable else "安定後に再確認"})
                        compare(mid, "保存体積と計算根拠の一致", rounded(volume, 3) if volume is not None else None, rounded(result, 3))
        expected, unavailable = standalone_expected(member, members, snapshot.get("complete_project_snapshot") is True)
        if expected is None:
            item["geometry_check"] = unavailable
        else:
            item["independent_expected"] = {k: str(v) if v is not None else None for k, v in expected.items()}
            compare(mid, "独立した孤立矩形の面積式", rounded(area, 2) if area is not None else None, expected["area"])
            compare(mid, "独立した孤立矩形の体積式", rounded(volume, 3) if volume is not None else None, expected["volume"])
        per_member.append(item)
    totals = {tp: {k: str(v) if isinstance(v, D) else v for k, v in row.items()} for tp, row in sums.items()}
    for tp, group in (snapshot.get("summary") or {}).get("by_type", {}).items():
        if tp not in sums:
            continue
        for key, field in (("area", "formwork"), ("volume", "concrete")):
            if sums[tp]["unknown_" + key] == 0:
                compare(None, tp + " 種別集計 " + key, dec(group.get(field)), sums[tp][key])
    return {"stable_calculation_state": stable, "member_count": len(members), "findings": findings,
            "finding_count": len(findings), "by_type_known_subtotals": totals, "members": per_member,
            "limitation": "入力を前提とした算術確認。原図との一致・接続の差分・未確認形状は別途確認が必要"}


def self_test():
    def member(tp="BEM", **extra):
        return {"id": "m1", "floor_id": "f1", "type": tp, "width": 5, "depth": .3, "height": .6,
                "pos_x": 0, "pos_y": 0, "pos_z": 0, "geometry_kind": "axis_aligned_box", **extra}
    checks = 0
    beam = member()
    assert standalone_expected(beam, [beam], True)[0] == {"area": D("7.86"), "volume": D("0.900")}; checks += 1
    beam = member("FGB")
    assert standalone_expected(beam, [beam], True)[0]["area"] == D("6.36"); checks += 1
    beam["bottom_face_policy"] = "include"
    assert standalone_expected(beam, [beam], True)[0]["area"] == D("7.86"); checks += 1
    slab = member("SLB", width=4, depth=3, height=.15, bottom_face_policy="exclude")
    assert standalone_expected(slab, [slab], True)[0] == {"area": D("0.00"), "volume": D("1.800")}; checks += 1
    assert adopted(member(formwork_area=None, formwork_area_sfcgal=None))[0] is None; checks += 1
    other = member(id="m2", pos_x=5)
    assert standalone_expected(beam, [beam, other], True)[0] is None; checks += 1
    assert rounded(D("1.2345"), 3) == D("1.235"); checks += 1
    snapshot = {"stable_calculation_state": True, "members": [member("COL", formwork_area_sfcgal=.04, concrete_volume=.001)],
                "summary": {"by_type": {"COL": {"formwork": .04, "concrete": 0}}}}
    assert any("種別集計 volume" in f["kind"] for f in audit(snapshot)["findings"]); checks += 1
    assert box_union_volume([((D(0), D('.8')), (D(0), D(1)), (D(0), D(1))),
                             ((D('.2'), D(1)), (D(0), D(1)), (D(0), D(1)))]) == 1; checks += 1
    def rectangle(m):
        w, d = D(str(m['width'])), D(str(m['depth'])); x, y = D(str(m['pos_x'])), D(str(m['pos_y']))
        x0, x1, y0, y1 = x-w/2, x+w/2, y-d/2, y+d/2
        return f'POLYGON(({x0} {y0},{x1} {y0},{x1} {y1},{x0} {y1},{x0} {y0}))'
    beam = member(); beam['geometry_wkt'] = rectangle(beam)
    slab = member('SLB', id='m2', width=5, depth=3, height=.15, pos_z=.225)
    slab['geometry_wkt'] = rectangle(slab)
    snapshot = {'complete_project_snapshot': True, 'members': [beam, slab]}
    result = audit_axis_box_volumes(snapshot)
    expected = {row['member_id']: D(row['independent_remaining_m3']) for row in result['members']}
    assert expected == {'m1': D('.900'), 'm2': D('2.025')}; checks += 1
    column = member('COL', id='m3', width=.3, depth=.3, height=3)
    column['geometry_wkt'] = rectangle(column)
    result = audit_axis_box_volumes({'complete_project_snapshot': True, 'members': [slab, column]})
    assert next(row['independent_remaining_m3'] for row in result['members'] if row['member_id']=='m2') == '2.250'; checks += 1
    print(json.dumps({"self_test_passed": checks}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("snapshot", nargs="?", help="private JSON path; defaults to stdin")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--axis-volumes", action="store_true")
    parser.add_argument("--complete-project-snapshot", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        self_test()
    else:
        with open(args.snapshot) if args.snapshot else sys.stdin as stream:
            snapshot = json.load(stream)
        if args.complete_project_snapshot:
            snapshot['complete_project_snapshot'] = True
        result = audit_axis_box_volumes(snapshot) if args.axis_volumes else audit(snapshot)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        failed = result.get('remainder_mismatch_count', 0) if args.axis_volumes else any(f["status"] == "mismatch" for f in result["findings"])
        sys.exit(1 if failed else 0)
