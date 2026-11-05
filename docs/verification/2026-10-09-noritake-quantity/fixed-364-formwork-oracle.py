"""Independent integer-coordinate face/contact oracle for fixed assumed boxes.

No product modules, spatial libraries, SQL, customer drawing or AI are used.
At each possible boundary plane, compare exact left/right occupancy in 2D cells.
This measures external boundary directly; it never builds or measures a mesh.
"""
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
UNIT = 2000
PRIORITY = {'FND': 1, 'FGB': 1, 'COL': 2}


def area(rectangles):
    """Independent interval sweep for the exact union of half-mm rectangles."""
    if not rectangles:
        return 0
    result = 0
    edges = sorted({r[i] for r in rectangles for i in (0, 2)})
    for left, right in zip(edges, edges[1:]):
        intervals = sorted((r[1], r[3]) for r in rectangles if r[0] <= left and r[2] >= right)
        if not intervals:
            continue
        start, stop = intervals[0]
        length = 0
        for lower, upper in intervals[1:]:
            if lower > stop:
                length += stop - start
                start, stop = lower, upper
            else:
                stop = max(stop, upper)
        result += (right-left)*(length+stop-start)
    return result


def clip(a, b):
    result = (max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3]))
    return result if result[0] < result[2] and result[1] < result[3] else None


def intersects(a, b):
    return all(max(a[i], b[i]) < min(a[i+3], b[i+3]) for i in range(3))


def contains_twice_point(box, point):
    return all(2*box[i] < point[i] < 2*box[i+3] for i in range(3))


def external_faces(target, cuts, axes=(0, 1, 2)):
    """Plane slices and two exact midpoint probes; no epsilon or solid meshing."""
    cuts = [b for b in cuts if intersects(target, b)]
    boundaries = [sorted({target[a], target[a+3]} | {
        coordinate for b in cuts for coordinate in (b[a], b[a+3])
        if target[a] < coordinate < target[a+3]}) for a in range(3)]
    faces = defaultdict(list)
    for axis in axes:
        u, v = [a for a in range(3) if a != axis]
        planes = boundaries[axis]
        for index, plane in enumerate(planes):
            side_samples = (None if index == 0 else planes[index-1]+plane,
                            None if index == len(planes)-1 else plane+planes[index+1])
            for u0, u1 in zip(boundaries[u], boundaries[u][1:]):
                for v0, v1 in zip(boundaries[v], boundaries[v][1:]):
                    occupancy = []
                    for sample in side_samples:
                        if sample is None:
                            occupancy.append(False)
                            continue
                        point = [0, 0, 0]
                        point[axis], point[u], point[v] = sample, u0+u1, v0+v1
                        occupancy.append(contains_twice_point(target, point)
                                         and not any(contains_twice_point(b, point) for b in cuts))
                    if occupancy[0] != occupancy[1]:
                        sign = 1 if occupancy[0] else -1
                        faces[(axis, plane, sign)].append((u0, v0, u1, v1))
    return faces


def decimal_area(integer_area):
    return Decimal(integer_area) / (UNIT*UNIT)


def rounded(value):
    return value.quantize(Decimal('.01'), rounding=ROUND_HALF_UP)


def number(value):
    return format(value, 'f')


def analytic_checks():
    # These metres-based cases validate independent surface measurement against
    # closed formulas, not against the product's PostGIS implementation.
    cases = [
        ((0,0,0,3,3,1), [(1,1,-1,2,2,2)], 32),
        ((0,0,0,3,2,1), [(1,1,-1,2,3,2)], 22),
        ((0,0,0,3,3,3), [(.9,-1,-1,1.1,4,4),(-1,.9,-1,4,1.1,4)], Decimal('82.88')),
    ]
    for target, cuts, expected in cases:
        convert = lambda b: tuple(int(Decimal(str(v))*UNIT) for v in b)
        faces = external_faces(convert(target), [convert(c) for c in cuts])
        assert decimal_area(sum(area(rects) for rects in faces.values())) == expected
    assert area([(0,0,4,3),(2,0,6,3)]) == 18
    return 4


def main():
    output = HERE / 'fixed-364-formwork-oracle.json'
    assert not output.exists(), 'Keep earlier oracle evidence'
    checks = analytic_checks()
    source_path = HERE / 'fixed-364-volume-oracle.json'
    source_bytes = source_path.read_bytes()
    source = json.loads(source_bytes)
    rows = source['rows']
    assert len(rows) == 364 and set(r['type'] for r in rows) == set(PRIORITY)
    actual_path = HERE / 'geometry/fixed-b-member-basis.json'
    actual_bytes = actual_path.read_bytes()
    actual = {row['name']: row for row in json.loads(actual_bytes)}
    assert set(actual) == {row['name'] for row in rows}
    output_rows = []
    totals = defaultdict(lambda: {'count': 0, 'gross': Decimal(0), 'deduction': Decimal(0),
                                 'rounded_b': Decimal(0), 'actual_b': Decimal(0), 'mismatches': 0})
    mismatches = []
    for member in sorted(rows, key=lambda r: r['name']):
        target, kind = member['bounds_half_mm'], member['type']
        higher = [r for r in rows if PRIORITY[r['type']] < PRIORITY[kind]]
        cuts = [r['bounds_half_mm'] for r in higher]
        axes = (0,1,2) if kind == 'FGB' else (0,1)
        planes = external_faces(target, cuts, axes)
        if kind == 'FGB':
            long_axis = 0 if target[3]-target[0] >= target[4]-target[1] else 1
            planes = {key: rectangles for key, rectangles in planes.items()
                      if key[0] != long_axis and not (key[0] == 2 and key[2] == 1)}
        gross = deduction = 0
        plane_rows = []
        for (axis, plane, sign), rectangles in sorted(planes.items()):
            plane_gross = area(rectangles)
            qualified = []
            contacts = []
            u,v = [a for a in range(3) if a != axis]
            for other in higher:
                bounds = other['bounds_half_mm']
                # Existing contact contract: original face touches the other box,
                # and its outward 1 mm displacement lies inside the other box.
                if not (bounds[axis] <= plane <= bounds[axis+3]
                        and bounds[axis] <= plane+sign*2 <= bounds[axis+3]):
                    continue
                cross_section = (bounds[u], bounds[v], bounds[u+3], bounds[v+3])
                contact_rects = [c for rect in rectangles if (c := clip(rect, cross_section))]
                contact_area = area(contact_rects)
                if not contact_area:
                    continue
                deduct = rounded(decimal_area(contact_area)) > Decimal(1)
                contacts.append({'member': other['name'], 'exact_area_m2': number(decimal_area(contact_area)),
                                 'rounded_for_threshold_m2': number(rounded(decimal_area(contact_area))),
                                 'deducted': deduct})
                if deduct:
                    qualified.extend(contact_rects)
            plane_deduction = area(qualified)
            assert plane_deduction <= plane_gross
            gross += plane_gross
            deduction += plane_deduction
            plane_rows.append({'axis': 'XYZ'[axis], 'coordinate_m': number(Decimal(plane)/UNIT),
                               'normal_sign': sign, 'gross_exact_m2': number(decimal_area(plane_gross)),
                               'deduction_union_exact_m2': number(decimal_area(plane_deduction)),
                               'contacts': contacts})
        expected = rounded(decimal_area(gross-deduction))
        saved = Decimal(str(actual[member['name']]['area_b']))
        saved_reason = actual[member['name']]['input_values']
        delta = saved-expected
        totals[kind]['count'] += 1
        totals[kind]['gross'] += decimal_area(gross)
        totals[kind]['deduction'] += decimal_area(deduction)
        totals[kind]['rounded_b'] += expected
        totals[kind]['actual_b'] += saved
        totals[kind]['mismatches'] += delta != 0
        record = {'name': member['name'], 'type': kind, 'gross_exact_m2': number(decimal_area(gross)),
                  'deduction_exact_m2': number(decimal_area(deduction)),
                  'net_exact_m2': number(decimal_area(gross-deduction)), 'oracle_b_m2': number(expected),
                  'actual_b_m2': number(saved), 'actual_minus_oracle_m2': number(delta),
                  'actual_saved_gross_faces_area': saved_reason.get('gross_faces_area'),
                  'actual_saved_contact_deduction': saved_reason.get('contact_deduction'), 'planes': plane_rows}
        output_rows.append(record)
        if delta:
            mismatches.append({k: record[k] for k in ('name','type','oracle_b_m2','actual_b_m2','actual_minus_oracle_m2')})
    result = {'checked_at_utc': datetime.now(timezone.utc).isoformat(),
              'status': 'PASS' if not mismatches else 'MISMATCH', 'member_count': len(rows),
              'mathematical_self_checks_passed': checks, 'product_code_imported': False,
              'geometry_library_used': False, 'database_used': False,
              'input_volume_oracle_sha256': hashlib.sha256(source_bytes).hexdigest(),
              'actual_dump_sha256': hashlib.sha256(actual_bytes).hexdigest(),
              'fixture_sha256': source['fixture_sha256'],
              'method': 'Exact integer half-mm boundary-plane occupancy; independent rectangle union sweep',
              'contract': {'priority': PRIORITY, 'mode': 'standard', 'contact_threshold_m2': '1.00',
                           'threshold_comparison': 'HALF_UP 2 decimals, strictly greater than 1.00',
                           'contact_unit': 'same member / exact plane / normal direction / same other member',
                           'contact_nudge_m': '0.001', 'qualified_contact_overlap': 'union, not summed twice',
                           'edge_face_policy': 'exclude', 'top_faces': 'excluded',
                           'COL_FND_bottom': 'excluded by supported face-type contract',
                           'FGB_bottom': 'included, no per-member exclusion specified',
                           'openings_slopes_nonrectangular_members': 'absent from fixed fixture'},
              'oracle_b_sum_m2': number(sum(t['rounded_b'] for t in totals.values())),
              'actual_b_sum_m2': number(sum(t['actual_b'] for t in totals.values())),
              'legacy_b_sum_m2': '11462.59',
              'actual_minus_legacy_b_m2': number(sum(t['actual_b'] for t in totals.values())-Decimal('11462.59')),
              'by_type': {kind: {key: number(value) if isinstance(value,Decimal) else value
                                  for key,value in fields.items()} for kind,fields in sorted(totals.items())},
              'mismatch_count': len(mismatches), 'mismatches': mismatches,
              'limits': ['Tests the stated software contract on fixed assumed boxes, not complete construction net quantities.',
                         'Same-priority FND/FGB intersections remain undeducted.',
                         'Old B per-member/face evidence was not provided; the legacy total alone cannot prove its precise error mechanism.',
                         'This does not independently establish the regulatory correctness of every selected software policy.'],
              'rows': output_rows}
    output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({key:value for key,value in result.items() if key != 'rows'},ensure_ascii=True,indent=2))


if __name__ == '__main__':
    main()
