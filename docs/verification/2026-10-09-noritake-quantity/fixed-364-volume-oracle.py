"""Independent exact volume oracle for the historical fixed-364 dimension fixture.

Reads the original fixture only. No product module, geometry library, database,
source drawing, or AI service is used. Bounds use integer half-millimetre units;
union volume is integrated across independent axis-aligned boundary cells.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
FIXTURE = ROOT / 'docs/verification/2026-08-26-jww-manual-validation/ground-truth.json'
FIXTURE_SHA = 'f4c0f604be69087d451fa757508847279172cb3056e5f60d326af9ce3d6d3540'
UNIT_PER_M = 2000
UNIT3_PER_M3 = UNIT_PER_M ** 3
# This is the explicitly reviewed CURRENT product ordering, not a proposed rule.
PRIORITY = {'FND': 1, 'FGB': 1, 'COL': 2}
Bounds = tuple[int, int, int, int, int, int]


@dataclass(frozen=True)
class Box:
    name: str
    kind: str
    bounds: Bounds


def half_mm_from_m(value) -> int:
    scaled = Decimal(str(value)) * UNIT_PER_M
    assert scaled == scaled.to_integral_value(), 'Fixture is outside half-mm input grid'
    return int(scaled)


def volume(bounds: Bounds) -> int:
    return (bounds[3] - bounds[0]) * (bounds[4] - bounds[1]) * (bounds[5] - bounds[2])


def intersection(a: Bounds, b: Bounds) -> Bounds | None:
    clipped = tuple(max(a[i], b[i]) for i in range(3)) + tuple(min(a[i], b[i]) for i in range(3, 6))
    return clipped if all(clipped[i] < clipped[i + 3] for i in range(3)) else None


def union_volume(boxes: list[Bounds]) -> int:
    """Exact x/y boundary cells with a merged z-interval length in every cell."""
    if not boxes:
        return 0
    total = 0
    xs = sorted({b[i] for b in boxes for i in (0, 3)})
    for x0, x1 in zip(xs, xs[1:]):
        active_x = [b for b in boxes if b[0] <= x0 and b[3] >= x1]
        ys = sorted({b[i] for b in active_x for i in (1, 4)})
        for y0, y1 in zip(ys, ys[1:]):
            intervals = sorted((b[2], b[5]) for b in active_x if b[1] <= y0 and b[4] >= y1)
            if not intervals:
                continue
            lo, hi = intervals[0]
            length = 0
            for start, end in intervals[1:]:
                if start > hi:
                    length += hi - lo
                    lo, hi = start, end
                else:
                    hi = max(hi, end)
            total += (x1 - x0) * (y1 - y0) * (length + hi - lo)
    return total


def decimal_volume(integer_volume: int) -> Decimal:
    return Decimal(integer_volume) / UNIT3_PER_M3


def rounded(value: Decimal, digits=3) -> Decimal:
    return value.quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)


def string(value: Decimal) -> str:
    return format(value, 'f')


def build_boxes(truth: dict) -> list[Box]:
    boxes = []
    for placement in truth['placements']:
        grid = placement['grid']
        x = half_mm_from_m(placement['position_m']['x'])
        y = half_mm_from_m(placement['position_m']['y'])
        for kind, raw in (('FND', placement['foundation']), ('COL', placement['column'])):
            width = raw['formwork_width_mm'] if kind == 'FND' else raw['width_mm']
            depth = raw['formwork_depth_mm'] if kind == 'FND' else raw['depth_mm']
            bottom, top = raw['bottom_mm_from_1fl'], raw['top_mm_from_1fl']
            assert top - bottom == raw['height_mm']
            prefix = raw['symbol'] + (f"-{raw['baseplate_symbol']}" if kind == 'COL' else '')
            boxes.append(Box(f"{kind}-{prefix}@{grid['x']}-{grid['y']}", kind,
                             (x-width, y-depth, 2*bottom, x+width, y+depth, 2*top)))
    for raw in truth['ground_beams']:
        assert raw['direction'] in ('X', 'Y')
        axis = raw['direction']
        length, breadth = raw['centerline_length_mm'], raw['outer_width_mm']
        start, end = raw['start_position_m'], raw['end_position_m']
        assert half_mm_from_m(end['x'] - start['x']) == (2*length if axis == 'X' else 0)
        assert half_mm_from_m(end['y'] - start['y']) == (2*length if axis == 'Y' else 0)
        x = half_mm_from_m(start['x']) + (length if axis == 'X' else 0)
        y = half_mm_from_m(start['y']) + (length if axis == 'Y' else 0)
        width, depth = (length, breadth) if axis == 'X' else (breadth, length)
        bottom = raw['selected_outer_bottom_mm_from_1fl_for_injection']
        top = raw['selected_outer_top_mm_from_1fl_for_injection']
        assert top - bottom == raw['selected_outer_height_mm_for_injection']
        start_grid, end_grid = raw['start_grid'], raw['end_grid']
        name = f"FGB-{raw['symbol']}@{start_grid['x']}-{start_grid['y']}:{end_grid['x']}-{end_grid['y']}"
        boxes.append(Box(name, 'FGB', (x-width, y-depth, 2*bottom, x+width, y+depth, 2*top)))
    assert Counter(b.kind for b in boxes) == {'FND': 96, 'COL': 96, 'FGB': 172}
    assert len({b.name for b in boxes}) == 364
    assert all(volume(b.bounds) > 0 for b in boxes)
    return boxes


def main() -> None:
    output = Path(__file__).with_suffix('.json')
    if output.exists():
        raise RuntimeError('Existing oracle evidence must not be overwritten')
    raw = FIXTURE.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == FIXTURE_SHA
    truth = json.loads(raw, parse_float=Decimal)
    boxes = build_boxes(truth)
    rows = []
    by_type = defaultdict(lambda: {'count': 0, 'gross': 0, 'removed': 0, 'remaining': 0,
                                  'old_rounded': Decimal(0), 'new_rounded': Decimal(0),
                                  'old_formwork': Decimal(0), 'changed': 0})
    for box in sorted(boxes, key=lambda b: b.name):
        cutters = [(other.name, intersection(box.bounds, other.bounds)) for other in boxes
                   if PRIORITY[other.kind] < PRIORITY[box.kind]]
        cutters = [(name, bounds) for name, bounds in cutters if bounds is not None]
        gross = volume(box.bounds)
        removed = union_volume([bounds for _, bounds in cutters])
        remaining = gross - removed
        assert 0 <= remaining <= gross
        before, after = rounded(decimal_volume(gross)), rounded(decimal_volume(remaining))
        width, depth, height = [Decimal(box.bounds[i+3]-box.bounds[i])/UNIT_PER_M for i in range(3)]
        area = ((min(width, depth)+2*height)*max(width, depth) if box.kind == 'FGB'
                else 2*(width+depth)*height)
        aggregate = by_type[box.kind]
        aggregate['count'] += 1
        aggregate['gross'] += gross
        aggregate['removed'] += removed
        aggregate['remaining'] += remaining
        aggregate['old_rounded'] += before
        aggregate['new_rounded'] += after
        aggregate['old_formwork'] += rounded(area, 2)
        aggregate['changed'] += before != after
        rows.append({'name': box.name, 'type': box.kind,
                     'bounds_half_mm': box.bounds,
                     'gross_exact_m3': string(decimal_volume(gross)),
                     'higher_priority_overlap_union_m3': string(decimal_volume(removed)),
                     'remaining_exact_m3': string(decimal_volume(remaining)),
                     'legacy_rounded_m3': string(before), 'current_contract_rounded_m3': string(after),
                     'rounded_change_m3': string(after-before),
                     'subtracting_members': [name for name, _ in cutters],
                     'naive_sum_intersections_m3': string(decimal_volume(sum(volume(b) for _, b in cutters)))})
    old_total = sum(a['old_rounded'] for a in by_type.values())
    new_total = sum(a['new_rounded'] for a in by_type.values())
    old_area = sum(a['old_formwork'] for a in by_type.values())
    assert old_total == truth['manual_totals']['total_concrete_m3'] == Decimal('5967.848')
    assert old_area == truth['manual_totals']['total_formwork_m2'] == Decimal('11607.07')
    total_union = union_volume([b.bounds for b in boxes])
    fnd = [b.bounds for b in boxes if b.kind == 'FND']
    fgb = [b.bounds for b in boxes if b.kind == 'FGB']
    fnd_union, fgb_union = union_volume(fnd), union_volume(fgb)
    priority1_union = union_volume(fnd+fgb)
    current_exact = sum(a['remaining'] for a in by_type.values())
    priority1_gross = sum(volume(b) for b in fnd+fgb)
    assert current_exact-total_union == priority1_gross-priority1_union
    assert hashlib.sha256(FIXTURE.read_bytes()).hexdigest() == FIXTURE_SHA
    result = {
        'created_at_utc': datetime.now(timezone.utc).isoformat(), 'status': 'INDEPENDENT_ORACLE_COMPUTED',
        'product_comparison_performed': False, 'database_used': False, 'product_code_imported': False,
        'fixture_sha256': FIXTURE_SHA, 'fixture_unchanged': True,
        'method': 'Integer half-mm bounds; exact x/y boundary cells and merged z intervals',
        'scope': 'Fixed assumed boxes only; not new drawing extraction, construction net acceptance, or formwork B oracle',
        'member_types': dict(Counter(b.kind for b in boxes)),
        'frustum_pit_nonrectangular_or_opening_members': 0,
        'priority_contract': PRIORITY,
        'legacy_formula_a_m2': string(old_area), 'legacy_rounded_sum_m3': string(old_total),
        'current_contract_exact_sum_m3': string(decimal_volume(current_exact)),
        'current_contract_member_rounded_sum_m3': string(new_total),
        'rounded_change_m3': string(new_total-old_total),
        'global_geometric_union_m3': string(decimal_volume(total_union)),
        'residual_equal_priority_double_count_m3': string(decimal_volume(current_exact-total_union)),
        'equal_priority_overlap_detail': {
            'fnd_fgb_intersection_m3': string(decimal_volume(fnd_union+fgb_union-priority1_union)),
            'fgb_self_union_duplicate_m3': string(decimal_volume(sum(volume(b) for b in fgb)-fgb_union)),
            'fnd_self_union_duplicate_m3': string(decimal_volume(sum(volume(b) for b in fnd)-fnd_union)),
        },
        'by_type': {kind: {'count': a['count'], 'changed_rounded_members': a['changed'],
                          'gross_exact_m3': string(decimal_volume(a['gross'])),
                          'removed_exact_m3': string(decimal_volume(a['removed'])),
                          'remaining_exact_m3': string(decimal_volume(a['remaining'])),
                          'legacy_rounded_sum_m3': string(a['old_rounded']),
                          'current_contract_member_rounded_sum_m3': string(a['new_rounded'])}
                    for kind, a in sorted(by_type.items())},
        'limitations': [
            'The four original beam assumptions are retained, not reinterpreted as measured facts.',
            'FND and FGB have equal priority; their overlaps are not deducted in this product contract.',
            'The global geometric union is a diagnostic, not a silently substituted regulatory quantity.',
            'No field construction, source dimensions, bottom formwork necessity, or current AI accuracy is certified.',
            'Formwork A is a legacy formula check; formwork B requires a separate face/contact oracle.',
        ],
        'rows': rows,
    }
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    print(json.dumps({k: v for k, v in result.items() if k != 'rows'}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
