"""Combine one full-image run with a focused rerun after test-fixture fixes.

The original failures remain recorded. No claim is made that the original full
command exited zero. Every failed case must pass, except the explicitly absent
real-project baseline in the isolated empty database.
"""
import hashlib
import json
import xml.etree.ElementTree as ET
from pathlib import Path

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
TEST_FIXES = {'tests/test_audit_report_uncertainty.py', 'tests/test_baseline_snapshot.py',
              'tests/test_calculation.py', 'tests/test_export_api.py', 'tests/test_member_schedules.py',
              'tests/test_org_scope.py', 'tests/test_quantity_basis.py'}


def cases(path):
    return {(case.attrib.get('classname'), case.attrib['name']): case
            for case in ET.parse(path).getroot().iter('testcase')}


def main():
    proof = OUT / 'image-tests'
    full = json.loads((proof / 'backend-full-result.json').read_text())
    focused = json.loads((proof / 'backend-fixture-final-result.json').read_text())
    last = json.loads((proof / 'backend-schedule-final-result.json').read_text())
    assert last['exit_code'] == 0
    for report in (full, focused, last):
        assert all(report[key] for key in ('fixed_unchanged', 'frozen_unchanged',
            'current_matches_fixed', 'repo_contract_unchanged', 'image_tag_still_matches'))
    assert full['image_id'] == focused['image_id'] == last['image_id']
    before, after = full['source_hashes'], last['source_hashes']
    assert set(before) == set(after)
    changed = {name for name in before if before[name] != after[name]}
    assert changed <= TEST_FIXES
    assert all(name in focused['command'] for name in changed), 'Rerun every changed test module'
    last_changed = {name for name in after if focused['source_hashes'][name] != after[name]}
    assert last_changed == {'tests/test_member_schedules.py'}
    assert all(name in last['command'] for name in last_changed)
    for name, digest in after.items():
        assert hashlib.sha256((ROOT / 'backend' / name).read_bytes()).hexdigest() == digest
    old, new = cases(proof / 'backend-full-junit.xml'), cases(proof / 'backend-fixture-final-junit.xml')
    latest = cases(proof / 'backend-schedule-final-junit.xml')
    # Every remaining failure in the broader fixture rerun must pass now.
    for key, case in new.items():
        if case.find('failure') is not None or case.find('error') is not None:
            assert key in latest
            assert all(latest[key].find(tag) is None for tag in ('failure', 'error', 'skipped'))
    new.update(latest)
    failures = {key: item for key, item in old.items() if item.find('failure') is not None or item.find('error') is not None}
    assert failures, 'Use direct full success evidence when no repairs were needed'
    resolved = []
    for key in failures:
        assert key in new, 'A failed case was not rechecked: ' + str(key)
        case = new[key]
        assert case.find('failure') is None and case.find('error') is None
        skipped = case.find('skipped')
        if skipped is not None:
            assert key == ('tests.test_baseline_snapshot.TestCurrentQuantitiesMatchBaseline', 'test_no_unintended_quantity_drift')
            assert '隔離DBに実案件の表がありません' in skipped.attrib.get('message', '')
        resolved.append({'classname': key[0], 'name': key[1], 'outcome': 'skipped_absent_real_project' if skipped is not None else 'passed'})
    result = {'exit_code': 0, 'image_id': full['image_id'],
        'full_command_exit_code': full['exit_code'], 'full_test_suites': full['test_suites'],
        'focused_command_exit_code': focused['exit_code'], 'focused_test_suites': focused['test_suites'],
        'last_command_exit_code': last['exit_code'], 'last_test_suites': last['test_suites'],
        'changed_files': sorted(changed), 'product_source_unchanged': True,
        'all_original_failures_rechecked': True, 'resolutions': resolved,
        'final_source_files': len(after), 'final_source_hashes': after}
    (OUT / 'backend-final-validation.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps({key: value for key, value in result.items() if key not in {'final_source_hashes', 'resolutions'}}))


if __name__ == '__main__':
    main()
