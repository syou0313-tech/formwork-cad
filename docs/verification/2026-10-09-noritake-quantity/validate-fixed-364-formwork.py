"""Cross-check saved face/contact subtotals, without importing product code."""
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
oracle = json.loads((HERE / 'fixed-364-formwork-oracle.json').read_text())
actual = {r['name']: r for r in json.loads((HERE / 'geometry/fixed-b-member-basis.json').read_text())}
differences = []
for row in oracle['rows']:
    evidence = actual[row['name']]['input_values']
    for raw_key, saved_key in (('gross_exact_m2', 'gross_faces_area'), ('deduction_exact_m2', 'contact_deduction')):
        expected = Decimal(row[raw_key]).quantize(Decimal('.01'), rounding=ROUND_HALF_UP)
        saved = Decimal(str(evidence[saved_key]))
        if expected != saved:
            differences.append({'name': row['name'], 'field': saved_key,
                                'expected': str(expected), 'saved': str(saved)})
    assert evidence['mode'] == 'standard' and evidence['contact_threshold'] == 1.0
unknown = sum(r['input_values']['undetermined_contacts'] for r in actual.values())
fixture = HERE.parents[2] / 'docs/verification/2026-08-26-jww-manual-validation/ground-truth.json'
fixture_unchanged = hashlib.sha256(fixture.read_bytes()).hexdigest() == oracle['fixture_sha256']
result = {
    'status': 'PASS' if not differences and unknown == 0 and fixture_unchanged else 'MISMATCH',
    'members': len(actual), 'gross_and_contact_subtotal_comparisons': len(actual)*2,
    'subtotal_mismatch_count': len(differences), 'subtotal_mismatches': differences,
    'undetermined_actual_contacts': unknown, 'original_fixture_unchanged': fixture_unchanged,
    'oracle_contact_groups': sum(len(p['contacts']) for r in oracle['rows'] for p in r['planes']),
    'oracle_qualified_contact_groups': sum(c['deducted'] for r in oracle['rows'] for p in r['planes'] for c in p['contacts']),
    'measured_faces_by_type': {
        'FND': 'Four vertical outer faces; no top or bottom.',
        'FGB': 'Two long side faces plus bottom; long-axis end faces excluded.',
        'COL': 'All external vertical boundary after higher-priority difference; no top or bottom.'
    },
    'interpretation': 'New B is independently matched to the stated fixed-box contract. Old B lacks per-member/face evidence, so the exact historical error mechanism is not claimed.',
}
output = HERE / 'fixed-364-formwork-oracle-validation.json'
with output.open('x', encoding='utf-8') as stream:
    json.dump(result, stream, ensure_ascii=False, indent=2)
    stream.write('\n')
print(json.dumps(result, ensure_ascii=True, indent=2))
