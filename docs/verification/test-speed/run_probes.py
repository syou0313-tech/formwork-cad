"""隔離コピーだけで、基盤の守りを外す検査と構造変化の検出を実行する。

--output は担当の報告フォルダを指定。旧コードは --before に保存した conftest を渡す。
それぞれの重い実行は run_locked.py が共通の flock で包む。
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
POSITIVE = [f'tests/test_reset_probe.py::{name}' for name in (
    'test_01_commits_and_failed_transaction', 'test_02_empty_restarted_and_fresh_connection',
    'test_03_declared_schema_change', 'test_04_after_schema_change')]
SCHEMA_CATEGORIES = dict(index='indexes', column='columns', constraint='constraints',
                         sequence='sequences', type='types', table='relations',
                         function='functions', trigger='triggers')


def verified(name, status, result, evidence, log):
    if (result.get('cleaned') is not True or result.get('cleanup_errors')
            or result.get('public_containers_unchanged') is not True):
        return False
    reports = evidence.get('reports', [])
    failures = [r for r in reports if r['outcome'] == 'failed']
    if name in {'old', 'new'}:
        return (status == 0 and result.get('container_exit_code') == 0
                and evidence.get('collected') == POSITIVE
                and [r['nodeid'] for r in reports if r['when'] == 'call' and r['outcome'] == 'passed'] == POSITIVE
                and not failures)
    if status == 0 or result.get('container_exit_code') == 0:
        return False
    if name == 'before':
        return (result.get('container_exit_code') == 1 and '1 failed, 1 passed' in log
                and '通常試験の間で表が作り直されている' in log)
    if name in {'no-truncate', 'no-routing'}:
        target = POSITIVE[1 if name == 'no-truncate' else 2]
        reason = 'organizations' if name == 'no-truncate' else '構造変更試験へ入る前の表が残っている'
        return any(r['nodeid'] == target and r['when'] == 'call' for r in failures) and reason in log
    if any('test_91_must_not_run' in r['nodeid'] for r in reports):
        return False
    if name == 'connection':
        return ('unclosed connections' in log and any(r['when'] == 'teardown' and
                r['nodeid'].endswith('::test_92_unclosed_connection') for r in failures))
    target = f'tests/test_reset_probe.py::test_90_undeclared_schema_change[{name}]'
    return (any(r['nodeid'] == target and r['when'] == 'teardown' for r in failures)
            and 'Undeclared DB schema change' in log
            and any(event.get('nodeid') == target and event.get('unexpected') is True
                    and SCHEMA_CATEGORIES[name] in event.get('difference', {})
                    for event in evidence.get('schema_events', [])))


def verify_archive(output):
    rows = json.loads((output / 'probe-summary.json').read_text())
    for row in rows:
        label = 'probe-' + row['name']
        result = json.loads((output / f'ci-{label}-result.json').read_text())
        evidence_path = output / f'ci-{label}-pytest.json'
        evidence = json.loads(evidence_path.read_text()) if evidence_path.exists() else {}
        row['verified'] = verified(row['name'], row['exit_code'], result, evidence,
                                   (output / f'ci-{label}.log').read_text())
    (output / 'probe-verified.json').write_text(json.dumps(rows, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({row['name']: row['verified'] for row in rows}))
    return 0 if rows and all(row['verified'] for row in rows) else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--before', type=Path)
    parser.add_argument('--verify-only', action='store_true')
    parser.add_argument('--case', action='append', help='直した検査だけを新しい出力先で実行する')
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    if args.verify_only:
        return verify_archive(output)
    source = (ROOT / 'backend/tests/conftest.py').read_text()
    variants = {}
    for name, old, new in (
        ('no-truncate', 'await connection.execute(text(f"TRUNCATE TABLE {tables} RESTART IDENTITY RESTRICT"))', 'return'),
        ('no-routing', 'return node.path.name in _SCHEMA_RESET_MODULES or node.get_closest_marker("db_schema") is not None', 'return False'),
    ):
        assert source.count(old) == 1, f'{name}: mutation location changed'
        path = output / f'conftest-{name}.py'
        path.write_text(source.replace(old, new))
        variants[name] = path
    cases = []
    if args.before:
        cases.append(('before', 'truncate', POSITIVE, args.before.resolve(), 'call'))
    cases += [('old', 'recreate', POSITIVE, None, None), ('new', 'truncate', POSITIVE, None, None)]
    cases += [(name, 'truncate', POSITIVE, path, 'call') for name, path in variants.items()]
    cases += [(name, 'truncate', [f'tests/test_reset_probe.py::test_90_undeclared_schema_change[{name}]',
               'tests/test_reset_probe.py::test_91_must_not_run_after_schema_error'], None, 'teardown')
              for name in ('index', 'column', 'constraint', 'sequence', 'type', 'table', 'function', 'trigger')]
    cases.append(('connection', 'truncate', ['tests/test_reset_probe.py::test_92_unclosed_connection'], None, 'teardown'))
    if args.case:
        assert set(args.case).issubset({case[0] for case in cases}), 'unknown probe case'
        cases = [case for case in cases if case[0] in args.case]
    results = []
    for name, mode, targets, replacement, expected_failure in cases:
        label = 'probe-' + name
        command = [sys.executable, str(HERE / 'run_locked.py'), label, '--reset-mode', mode,
                   '--output', str(output), '--history-output', str(output / 'history.tsv'),
                   '--snapshot', str(output / f'input-{name}'), '--probe-source', str(HERE / 'reset_probe.py')]
        if replacement:
            command += ['--probe-conftest', str(replacement)]
        command += targets
        print(f'starting {label} (expected failure: {expected_failure})', flush=True)
        with (output / f'{label}-driver.log').open('w') as log:
            status = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT).returncode
        result_path = output / f'ci-{label}-result.json'
        result = json.loads(result_path.read_text())
        evidence_path = output / f'ci-{label}-pytest.json'
        evidence = json.loads(evidence_path.read_text()) if evidence_path.exists() else {}
        failures = [r for r in evidence.get('reports', []) if r['outcome'] == 'failed']
        log = (output / f'ci-{label}.log').read_text()
        ok = verified(name, status, result, evidence, log)
        results.append(dict(name=name, exit_code=status, expected_failure=expected_failure,
                            verified=ok, failures=failures, result=str(result_path), command=command))
        (output / 'probe-summary.json').write_text(json.dumps(results, ensure_ascii=False, indent=2) + '\n')
        print(f'{label}: exit={status}, verified={ok}', flush=True)
        if not ok:
            return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
