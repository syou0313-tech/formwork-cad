"""停止した旧版比較を保全し、既存の入力不足を明示して候補の比較を続ける。

旧版の成功10案件と、別実走で理由を回収した警告2案件を使う。警告は成功と
読み替えない。0寸法の同じ53部材・要再計算の維持・新しい失敗なしを要求し、
それらを含む3399部材の採用値/両面積/体積/固定/底面方針を既存の棚で比べる。
公開データや製品コードは変更しない。
"""
from collections import Counter
import copy
import datetime
import gzip
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import uuid

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIVATE = Path('/home/syou/backups/formwork-cad/after-v19-deploy')
OLD = '3a81209e7cc6aafee11d86d758220666b1d8fa8a'
NEW = '011354c6f0dfdedfb931668062c5aaa59c89cf15'
DUMP_SHA = 'ed8a66e96003272f4e15d8c742eed40878aa4d1c293bb7362fac925545dcdc93'
OLD_PRODUCT_SHA = '6c834b5a830dfc963a89910855374fc80972cd9900636e93b45338c4c6c09dd9'
OLD_STATE_SHA = '965550eb436664aba31185132f09ac1a014401aefe7a8d4343dbff3756868841'
FIELDS = ('adopted', 'formwork_area', 'formwork_area_sfcgal', 'concrete_volume', 'is_locked', 'bottom_face_policy')


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read(path):
    return json.loads(path.read_text())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def incomplete_inputs(dump, inventory):
    """製品の判定を呼ばず、固定退避の対象部材の0寸法を独立に特定する。"""
    targets = {r['id'] for r in inventory if r['has_organization'] and r['members'] > 0}
    tables, current, columns = {}, None, []
    with gzip.open(dump, 'rt', encoding='utf-8') as handle:
        for line in handle:
            if current:
                if line.rstrip('\r\n') == '\\.':
                    current = None
                else:
                    values = line.rstrip('\r\n').split('\t')
                    assert len(values) == len(columns)
                    tables[current].append(dict(zip(columns, values)))
            elif line.startswith('COPY '):
                table = line.split()[1]
                if table in ('public.floors', 'public.members'):
                    assert table not in tables
                    current = table
                    columns = line.split('(', 1)[1].rsplit(')', 1)[0].split(', ')
                    tables[table] = []
    assert current is None
    floors = {row['id']: row['project_id'] for row in tables['public.floors']}
    expected, member_counts = {}, Counter()
    for row in tables['public.members']:
        pid = floors[row['floor_id']]
        if pid not in targets or row['is_deleted'] == 't':
            continue
        member_counts[pid] += 1
        dims = {key: row[key] for key in ('width', 'depth', 'height')}
        # 今回判明した不備は0のみ。他の不備を広く許容しない。
        assert all(value != '\\N' and float(value) >= 0 and float(value) < float('inf') for value in dims.values())
        if any(float(value) == 0 for value in dims.values()):
            assert row['type'] in ('FGB', 'COL', 'FND', 'SLB', 'STR')
            expected.setdefault(pid, {})[row['id']] = {'type': row['type'], 'dimensions': dims}
    assert member_counts == Counter({r['id']: r['members'] for r in inventory if r['id'] in targets})
    assert len(targets) == 12 and sum(member_counts.values()) == 3399
    assert sorted(map(len, expected.values())) == [25, 28]
    return expected


def validate_outcomes(product, expected, full_tasks):
    """既知の寸法不足以外の警告・失敗・途中計算を許容しない。"""
    projects = product['record']['projects']
    assert len(projects) == 12
    expected_short = {pid[:8]: rows for pid, rows in expected.items()}
    assert Counter(row['result_status'] for row in projects.values()) == {'success': 10, 'warning': 2}
    for short, item in projects.items():
        assert item['final_status'] == 'COMPLETED' and item['post_status'] == 202
        assert item['readiness_status'] == 200 and item['forced_full_calculation'] is True
        assert item['has_error'] is False and item['error'] is None
        if short not in expected_short:
            assert item['result_status'] == 'success'
        full = full_tasks.get(short)
        if short in expected_short:
            assert full is not None, '警告は本文と計算状態が必要'
        if full is None:
            continue  # 旧版の正常10件は、保存済みの成功状態を再利用する。
        result = full.get('result') or {}
        assert full['status'] == 'COMPLETED' and not full.get('error')
        assert result['status'] == item['result_status']
        assert result.get('mode') == 'optimized_batch'
        assert result.get('estimation_a') and not result['estimation_a'].get('error')
        assert result.get('geometry_failed_count') == 0 and result.get('geometry_failed_members') == []
        if short in expected_short:
            assert result['status'] == 'warning'
            assert result['cache_ineligible_count'] == len(expected_short[short])
            assert result['stale_cleared'] is False
        else:
            assert result['cache_ineligible_count'] == 0 and result['stale_cleared'] is True
    rows = product['rows']
    assert len(rows) == len({row['id'] for row in rows}) == 3399
    assert all(all(field in row for field in FIELDS) for row in rows)
    assert product['record']['worker_log']['raised'] == product['record']['worker_log']['tracebacks'] == 0


def old_evidence():
    original = read(PRIVATE / 'regression-start.json')
    scratch = Path(original['scratch'])
    raw = PRIVATE / 'regression/product-regression-3a81209.json'
    state_path = scratch / 'state.json'
    assert sha(raw) == OLD_PRODUCT_SHA and sha(state_path) == OLD_STATE_SHA
    product, state = read(raw), read(state_path)
    assert product['record']['commit'] == state['commit'] == OLD
    dump = Path(original['dump'])
    assert sha(dump) == state['dump_sha256'] == DUMP_SHA
    inventory = read(scratch / 'inventory-3a81209.json')
    assert len(inventory) == 15 and sum(row['members'] for row in inventory) == 3400
    expected = incomplete_inputs(dump, inventory)
    diagnosis = PRIVATE / 'warning-diagnosis-old'
    assert read(diagnosis / 'exit.json')['exit_code'] == 0
    diagnostic = read(diagnosis / 'product-warning-diagnosis.json')
    diagnostic_state = read(diagnosis / 'stack/state.json')
    assert diagnostic_state['commit'] == OLD and diagnostic_state['dump_sha256'] == DUMP_SHA
    assert diagnostic_state['image_ids'] == state['image_ids']
    assert set(diagnostic['record']['projects']) == {pid[:8] for pid in expected}
    full_tasks = {short: read(diagnosis / ('task-' + row['task_id'] + '.json'))
                  for short, row in diagnostic['record']['projects'].items()}
    a = {row['id']: row for row in product['rows']}
    b = {row['id']: row for row in diagnostic['rows']}
    assert len(b) == 108 and len(diagnostic['rows']) == 108
    assert all(all(a[mid][field] == row[field] for field in FIELDS) for mid, row in b.items())
    validate_outcomes(product, expected, full_tasks)
    for source_state in (state, diagnostic_state):
        down = source_state['down']
        assert all(down[key] for key in ('public_unchanged', 'image_unchanged', 'source_removed', 'compose_is_public_six'))
        assert not down['containers_left'] and not down['networks_left']
    return original, state_path, state, product, inventory, expected


def compare_known_member_errors(old_product, new_product, new_reasons, expected):
    """全体taskの例外と、部材ごとの計算見送りを分けて記録する。"""
    old_reasons = read(PRIVATE / 'warning-diagnosis-old/reasons-after.json')
    old_members = {r['id']: r['project_id'] for r in old_product['rows']}
    new_members = {r['id']: r['project_id'] for r in new_product['rows']}
    known_ids = {mid for mid, pid in old_members.items() if pid in expected}
    error_types = {'error', 'formwork_b_error'}

    def normalized(rows, members):
        out = {}
        for row in rows:
            if row['member_id'] not in members or row['calculation_type'] not in error_types:
                continue
            item = copy.deepcopy({key: row.get(key) for key in
                ('member_id', 'calculation_type', 'rule_applied', 'input_values', 'output_value', 'reasoning')})
            bottom = (item.get('input_values') or {}).get('bottom_formwork')
            if isinstance(bottom, dict):
                bottom.pop('calculation_run', None)  # 実走時刻だけを除き、理由や数値は保持。
            key = (row['member_id'], row['calculation_type'])
            assert key not in out, '同じ部材/種類のエラー根拠が重複'
            out[key] = item
        return out

    old = normalized(old_reasons, known_ids)
    new_all = normalized(new_reasons, set(new_members))
    new = {key: value for key, value in new_all.items() if key[0] in known_ids}
    changed = [key for key in set(old) | set(new) if old.get(key) != new.get(key)]
    assert len(old) == 92
    codes = Counter(tuple((row['input_values'].get('bottom_formwork') or {}).get('reason_codes') or []) for row in old.values())
    assert codes == {('DIMENSIONS_MISSING',): 53, ('INPUT_EVIDENCE_UNRESOLVED',): 39}
    return {'known_projects_old_error_records': len(old), 'known_projects_new_error_records': len(new),
            'known_projects_changed_error_records': len(changed),
            'known_dimension_skip_members': 53, 'known_unresolved_evidence_members': 39,
            'known_project_errors_equal_except_run_time': not changed,
            'other_project_error_records': len(new_all) - len(new),
            'changed_keys': [list(key) for key in sorted(changed)],
            'other_keys': [list(key) for key in sorted(set(new_all) - set(new))],
            'normalization': 'Only input_values.bottom_formwork.calculation_run is excluded.'}


def main():
    os.umask(0o077)
    original, old_state_path, old_state, old_product, inventory, expected = old_evidence()
    guard = load('continue_comparison_guard', HERE / 'compare_live.py')
    runner = load('continue_comparison_runner', HERE.parent / 'completion-condition-1/run_condition1.py')
    runner.DUMP = Path(original['dump'])
    # 測定だけを行う。元の成功限定比較の合格記録や公開用の入力は生成しない。
    runner.RESULT = HERE / 'candidate-measurement-result.json'
    runner.SCRATCH = PRIVATE / ('regression-candidate-' + uuid.uuid4().hex[:8])
    runner.PRIVATE = runner.SCRATCH / 'records'
    runner.STATE = runner.SCRATCH / 'state.json'
    prefix = 'fwc1-avcand-' + uuid.uuid4().hex[:8]
    runner.N = {key: prefix + '-' + key for key in runner.N}
    runner.NET = prefix + '-net'
    runner.FORCE_FULL.add('regression')
    assert not runner.RESULT.exists()
    assert not (runner.PRIVATE / 'product-regression-011354c.json').exists()
    assert not (runner.PRIVATE / 'regression-detail.json').exists()
    assert runner.public_state() == old_state['public_before']
    for tag, image_id in old_state['image_ids'].items():
        assert runner.sh(['docker', 'image', 'inspect', tag, '--format', '{{.Id}}']) == image_id
    original_call = runner.call
    terminal = {}

    def capture(url, token, method, path, *args, **kwargs):
        status, body = original_call(url, token, method, path, *args, **kwargs)
        if method == 'GET' and '/spatial-calc/tasks/' in path and status == 200:
            task = json.loads(body)
            if task.get('status') in ('COMPLETED', 'FAILED', 'CANCELLED'):
                task_id = path.rsplit('/', 1)[-1]
                terminal[task_id] = task
                runner.write_private(runner.SCRATCH / ('task-' + task_id + '.json'), task)
        return status, body

    runner.call = capture
    with guard.comparison_guard(PRIVATE, 7200) as stopping:
        start_path = PRIVATE / 'regression-resume-start.json'
        with start_path.open('x') as handle:
            json.dump({'pid': os.getpid(), 'started_at_utc': runner.now(), 'commits': [OLD, NEW],
                       'dump': str(runner.DUMP), 'scratch': str(runner.SCRATCH), 'containers': runner.N,
                       'network': runner.NET, 'original_start_record': str(PRIVATE / 'regression-start.json'),
                       'old_product_sha256': OLD_PRODUCT_SHA, 'old_state_sha256': OLD_STATE_SHA,
                       'accepted_warning_projects': 2, 'incomplete_dimension_members': 53}, handle, indent=2)
        runner.SCRATCH.mkdir(mode=0o700)
        runner.PRIVATE.mkdir(mode=0o700)
        (runner.SCRATCH / 'state-3a81209.json').write_bytes(old_state_path.read_bytes())
        (runner.PRIVATE / 'product-regression-3a81209.json').write_bytes(
            (PRIVATE / 'regression/product-regression-3a81209.json').read_bytes())
        runner.write_private(runner.SCRATCH / 'inventory-3a81209.json', inventory)
        log_errors = []
        try:
            runner.up(NEW)
            assert runner.load_state()['image_ids'] == old_state['image_ids']
            candidate_inventory = json.loads(runner.psql("""
                SELECT coalesce(json_agg(x), '[]'::json) FROM (
                  SELECT p.id, p.organization_id IS NOT NULL AS has_organization,
                    count(m.id) FILTER (WHERE NOT coalesce(m.is_deleted, false)) AS members
                  FROM projects p LEFT JOIN floors f ON f.project_id = p.id
                    LEFT JOIN members m ON m.floor_id = f.id GROUP BY p.id ORDER BY p.id
                ) x
            """))
            assert candidate_inventory == inventory
            runner.write_private(runner.SCRATCH / 'inventory-011354c.json', candidate_inventory)
            runner.run('regression')
            product = read(runner.PRIVATE / 'product-regression-011354c.json')
            # 判定より先に理由・状態を全件保全し、追加の失敗でも情報を失わない。
            ids = ','.join("'" + row['id'] + "'" for row in inventory if row['has_organization'] and row['members'] > 0)
            reasons = json.loads(runner.psql(f"""
                SELECT coalesce(json_agg(x), '[]'::json) FROM (
                    SELECT r.project_id::text, r.member_id::text, r.calculation_type, r.rule_applied,
                           r.input_values, r.output_value, r.reasoning, r.created_at::text
                    FROM calculation_reasons r JOIN members m ON m.id=r.member_id
                    WHERE r.project_id IN ({ids}) AND NOT coalesce(m.is_deleted,false)
                ) x
            """))
            runner.write_private(runner.SCRATCH / 'reasons-after.json', reasons)
            project_after = json.loads(runner.psql(f"SELECT json_agg(x) FROM (SELECT id::text, calculation_stale_at, calculation_stale_reason FROM projects WHERE id IN ({ids})) x"))
            runner.write_private(runner.SCRATCH / 'project-after.json', project_after)
            # 製品が実測した再利用不可のIDを取り、独立分類した0寸法53部材と完全一致を要求。
            code = '''from src.db.queries import spatial_queries as q
print("SELECT coalesce(json_agg(x), '[]'::json) FROM (SELECT m.id::text, f.project_id::text, m.type, m.width, m.depth, m.height FROM members m JOIN floors f ON f.id=m.floor_id JOIN projects p ON p.id=f.project_id WHERE p.organization_id IS NOT NULL AND ("+q._GEOMETRY_CACHE_MEMBER_SCOPE_SQL+") AND NOT COALESCE(("+q._GEOMETRY_CACHE_VALID_SQL+"),FALSE)) x")
'''
            query = runner.sh(['docker', 'exec', '-i', runner.N['api'], 'python', '-B', '-'], stdin=code)
            ineligible = json.loads(runner.psql(query))
            runner.write_private(runner.SCRATCH / 'ineligible-after.json', ineligible)
            member_errors = compare_known_member_errors(old_product, product, reasons, expected)
            runner.write_private(runner.SCRATCH / 'member-error-comparison.json', member_errors)
            full_tasks = {short: terminal[row['task_id']] for short, row in product['record']['projects'].items()}
            validate_outcomes(product, expected, full_tasks)
            expected_ids = {mid for rows in expected.values() for mid in rows}
            assert len(ineligible) == len({row['id'] for row in ineligible}) == 53
            assert {row['id'] for row in ineligible} == expected_ids
            for row in ineligible:
                wanted = expected[row['project_id']][row['id']]
                assert row['type'] == wanted['type']
                assert all(row[key] == float(wanted['dimensions'][key]) for key in ('width', 'depth', 'height'))
        finally:
            stopping['cleaning'] = True
            try:
                try:
                    for key in ('api', 'worker'):
                        try:
                            raw = subprocess.run(['docker', 'logs', runner.N[key]], capture_output=True, text=True, timeout=30)
                            with (runner.SCRATCH / (key + '.log')).open('x') as handle:
                                handle.write(raw.stdout + raw.stderr)
                            assert raw.returncode == 0
                        except Exception as error:
                            log_errors.append({'service': key, 'type': type(error).__name__})
                finally:
                    runner.down()
            finally:
                stopping['cleaning'] = False
        assert stopping['signal'] is None and not log_errors
        state = runner.load_state()
        assert state['down']['public_unchanged'] and state['down']['image_unchanged']
        assert not state['down']['containers_left'] and not state['down']['networks_left']
        runner.STATE.rename(runner.SCRATCH / 'state-011354c.json')
        runner.regress(OLD, NEW)
        report = read(runner.RESULT)
        report.update({
            'all_result_success': False, 'all_forced_full_calculation': True,
            'successful_calculations_by_commit': {OLD[:7]: 10, NEW[:7]: 10},
            'known_input_warnings_by_commit': {OLD[:7]: 2, NEW[:7]: 2},
            'incomplete_dimension_members': 53, 'new_warning_or_failed_projects': 0,
            'known_input_warnings_unchanged': True, 'all_members_included': True,
            'publication_gate_passed': False,
            'member_error_comparison': {key: value for key, value in member_errors.items() if key not in ('changed_keys', 'other_keys')},
            'inventory_by_commit': {key: {'total_projects': 15, 'compared_projects': 12,
                'excluded_no_members': 2, 'excluded_no_organization_with_members': 1} for key in (OLD[:7], NEW[:7])},
            'image_ids_by_commit': {OLD[:7]: old_state['image_ids'], NEW[:7]: state['image_ids']},
            'private_detail': str(runner.PRIVATE / 'regression-detail.json'),
            'isolated_run_directory': str(runner.SCRATCH), 'start_record': str(start_path),
            'old_evidence_reused': {'original_start_record': str(PRIVATE / 'regression-start.json'),
                                  'product_sha256': OLD_PRODUCT_SHA, 'state_sha256': OLD_STATE_SHA},
            'note': '候補だけの追加測定。旧版の全成功条件は終了1で保全。0寸法53部材の既存警告を成功へ変えず、同じ不足・要再計算と全3399部材を比較。数量完成や公開条件充足の証拠として自動採用しない。',
        })
        runner.RESULT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
        assert report['regression']['changed_members'] == 0
        print(json.dumps({'result': str(runner.RESULT), 'changed_members': 0,
                          'successful_projects': 10, 'known_input_warning_projects': 2, 'incomplete_members': 53}))


if __name__ == '__main__':
    main()
