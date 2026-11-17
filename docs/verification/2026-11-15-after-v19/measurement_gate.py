"""候補の追加測定を、未計算を隠さない非退行条件として公開前に照合する。"""
import hashlib
import json
from pathlib import Path
import re
from uuid import UUID

OLD = '3a81209e7cc6aafee11d86d758220666b1d8fa8a'
NEW = '011354c6f0dfdedfb931668062c5aaa59c89cf15'
DUMP_SHA = 'ed8a66e96003272f4e15d8c742eed40878aa4d1c293bb7362fac925545dcdc93'
MEASUREMENT_SHA = '54be8ba19d5eba85c2561260137aed815005013a74699cb79dc17ca839897f51'
OLD_PRODUCT_SHA = '6c834b5a830dfc963a89910855374fc80972cd9900636e93b45338c4c6c09dd9'
OLD_STATE_SHA = '965550eb436664aba31185132f09ac1a014401aefe7a8d4343dbff3756868841'
RESULT_NAME = 'candidate-measurement-result.json'
PRIMARY_NAME = 'candidate-measurement-primary-check.json'
FIELDS = ['adopted', 'formwork_area', 'formwork_area_sfcgal', 'concrete_volume', 'is_locked', 'bottom_face_policy']


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require_classification(report, primary):
    """原比較の失敗、工程の成功、部材の未計算を混同した証拠を拒否する。"""
    summary = report['regression']
    assert summary['old_commit'] == primary['old_commit'] == OLD, '旧版が固定版と違う'
    assert summary['new_commit'] == primary['new_commit'] == NEW, '候補が固定版と違う'
    assert summary['projects'] == 12 and summary['members'] == 3399, '比較母集団が違う'
    assert summary['changed_members'] == 0 and summary['all_completed'] is True, '部材差または未終了がある'
    assert report['dump_sha256'] == primary['same_dump_sha256'] == DUMP_SHA, '固定退避が違う'
    assert report['all_result_success'] is primary['all_result_success'] is False, '既存警告を全成功と扱っている'
    assert report['publication_gate_passed'] is primary['publication_gate_passed'] is False, '測定を自動公開判定へ読み替えている'
    assert report['all_forced_full_calculation'] is True and report['all_members_included'] is True, '対象を省略している'
    assert report['successful_calculations_by_commit'] == {OLD[:7]: 10, NEW[:7]: 10}, '正常工程の数が違う'
    assert report['known_input_warnings_by_commit'] == {OLD[:7]: 2, NEW[:7]: 2}, '既知警告の数が違う'
    assert report['known_input_warnings_unchanged'] is primary['known_input_warnings_unchanged'] is True, '警告が不一致'
    assert report['incomplete_dimension_members'] == primary['incomplete_dimension_members'] == 53, '0寸法の母集団が違う'
    assert report['new_warning_or_failed_projects'] == 0, '新しい工程警告/失敗がある'
    errors = report['member_error_comparison']
    assert errors['known_projects_old_error_records'] == errors['known_projects_new_error_records'] == 92, '既存の未計算92件が揃わない'
    assert errors['known_projects_changed_error_records'] == errors['other_project_error_records'] == 0, '新しい/変わった部材別エラーがある'
    assert errors['known_project_errors_equal_except_run_time'] is True, '未計算の理由が変わった'
    assert errors['known_dimension_skip_members'] == 53 and errors['known_unresolved_evidence_members'] == 39, '理由の内訳が違う'
    assert primary['exit_code'] == 0 and primary['non_regression_verified'] is True, '主担当の照合が未合格'
    assert primary['known_member_error_records'] == 92 and primary['dimension_skip_members'] == 53, '主担当の未計算件数が違う'
    assert primary['unresolved_input_evidence_members'] == 39 and primary['new_or_changed_member_error_records'] == 0, '主担当の理由照合が不一致'
    assert primary['original_comparison_exit_code_preserved'] == 1, '原比較の失敗が保全されていない'
    assert primary['compared_fields'] == FIELDS, '数量/固定の比較列が違う'
    assert primary['changed_members'] == primary['missing_members'] == primary['duplicate_members'] == 0, '部材差/欠落/重複がある'
    for flag in ('same_inventory', 'public_containers_unchanged', 'public_main_unchanged_and_clean',
                 'tested_product_and_inputs_unchanged', 'source_removed', 'actual_stale_state_verified'):
        assert primary[flag] is True, '主担当の守りが未成立: ' + flag
    assert primary['owned_containers_left'] == primary['owned_networks_left'] == 0, '隔離資源が残っている'
    expected_inventory = {'total_projects': 15, 'compared_projects': 12,
                          'excluded_no_members': 2, 'excluded_no_organization_with_members': 1}
    for short in (OLD[:7], NEW[:7]):
        assert report['inventory_by_commit'][short] == expected_inventory, '除外の母集団が違う'
        item = primary['by_commit'][short]
        assert all(item[key] == value for key, value in expected_inventory.items()), '主担当の母集団が違う'
        assert item['members'] == 3399 and item['successful_projects'] == 10 and item['known_input_warning_projects'] == 2
        assert item['source_matches_commit'] is True and item['all_calculations_forced'] is True
        assert item['worker_raised'] == item['worker_tracebacks'] == 0
    images = report['image_ids_by_commit']
    assert images[OLD[:7]] == images[NEW[:7]] == primary['same_image_ids'] and len(primary['same_image_ids']) == 3, '新旧の依存が違う'


def verify_measurement(stage, private):
    stage, private = Path(stage).resolve(strict=True), Path(private).resolve(strict=True)
    jobs = private.parent / 'after-v19-notice/final-jobs'
    report_path, primary_path = stage / RESULT_NAME, stage / PRIMARY_NAME
    report = json.loads(report_path.read_text())
    primary = json.loads(primary_path.read_text())
    require_classification(report, primary)
    assert primary['result_sha256'] == sha(report_path), '主担当照合後に測定結果が変わった'
    assert primary['measurement_source_sha256'] == sha(stage / 'continue_live_compare.py') == MEASUREMENT_SHA, '測定器が変わった'
    assert primary['primary_verifier_sha256'] == sha(jobs / 'check-final-comparison.py'), '主担当照合器が変わった'
    scratch = Path(report['isolated_run_directory']).resolve(strict=True)
    assert scratch.parent == private and re.fullmatch(r'regression-candidate-[0-9a-f]{8}', scratch.name), '測定の保存先が違う'
    detail = scratch / 'records/regression-detail.json'
    assert Path(report['private_detail']).resolve(strict=True) == detail, '明細の保存先が違う'
    files = primary['evidence_files']
    expected_paths = {
        **{name: scratch / (name + '.json') for name in
           ('ineligible-after', 'project-after', 'reasons-after', 'member-error-comparison')},
        'original-start': private / 'regression-start.json',
        'resume-start': private / 'regression-resume-start.json',
        'original-state': private / 'regression-20e56a24/state.json',
        'original-product': private / 'regression/product-regression-3a81209.json',
        'diagnostic-state': private / 'warning-diagnosis-old/stack/state.json',
        'diagnostic-product': private / 'warning-diagnosis-old/product-warning-diagnosis.json',
        'diagnostic-reasons': private / 'warning-diagnosis-old/reasons-after.json',
        'diagnostic-project': private / 'warning-diagnosis-old/project-after.json',
        'diagnostic-exit': private / 'warning-diagnosis-old/exit.json',
        'original-exit': jobs / 'comparison-exit.json',
        'candidate-exit': jobs / 'candidate-comparison-exit.json',
        'candidate-launch': jobs / 'candidate-comparison-launch.json',
        'detail': detail,
        'dump': private / 'pre-deploy-20261114T202203Z.sql.gz',
    }
    for short in (OLD[:7], NEW[:7]):
        expected_paths.update({
            'state:' + short: scratch / ('state-' + short + '.json'),
            'product:' + short: scratch / ('records/product-regression-' + short + '.json'),
            'inventory:' + short: scratch / ('inventory-' + short + '.json'),
        })
    tasks = {key for key in files if key.startswith(('candidate-task:', 'diagnostic-task:'))}
    assert set(files) == set(expected_paths) | tasks, '原証拠の集合が違う'
    assert sum(key.startswith('candidate-task:') for key in tasks) == 12
    assert sum(key.startswith('diagnostic-task:') for key in tasks) == 2
    seen = set()
    for name, item in files.items():
        path = Path(item['file']).resolve(strict=True)
        assert path.is_relative_to(private) or path.is_relative_to(jobs), '原証拠が指定保存先の外にある'
        assert path not in seen, '同じ原証拠を重複して数えている'
        seen.add(path)
        if name in tasks:
            kind, ident = name.split(':', 1)
            assert str(UUID(ident)) == ident
            wanted_parent = scratch if kind == 'candidate-task' else private / 'warning-diagnosis-old'
            assert path == wanted_parent / ('task-' + ident + '.json'), '処理本文の対応が違う'
        else:
            assert path == expected_paths[name], '原証拠の種類と保存先が対応しない: ' + name
        assert re.fullmatch(r'[0-9a-f]{64}', item['sha256']) and sha(path) == item['sha256'], '原証拠の指紋が変わった: ' + name
    for short in (OLD[:7], NEW[:7]):
        for kind in ('state', 'product', 'inventory'):
            assert primary['by_commit'][short][kind + '_sha256'] == files[kind + ':' + short]['sha256'], '版ごとの原証拠の指紋が対応しない'
    assert primary['start_record_sha256'] == files['resume-start']['sha256'], '開始記録の指紋が対応しない'
    assert primary['launch_exit_sha256'] == files['candidate-exit']['sha256'], '終了記録の指紋が対応しない'
    assert json.loads(expected_paths['original-exit'].read_text())['exit_code'] == 1, '原比較の失敗が保全されていない'
    assert json.loads(expected_paths['candidate-exit'].read_text())['exit_code'] == 0, '候補測定が正常終了していない'
    assert files['original-product']['sha256'] == files['product:' + OLD[:7]]['sha256'] == OLD_PRODUCT_SHA
    assert files['original-state']['sha256'] == files['state:' + OLD[:7]]['sha256'] == OLD_STATE_SHA
    assert files['dump']['sha256'] == DUMP_SHA
    assert Path(files['detail']['file']).resolve() == detail and files['detail']['sha256'] == primary['private_detail_sha256']
    assert json.loads(detail.read_text())['summary'] == report['regression']
    assert json.loads(detail.read_text())['changed'] == []
    return {'verified': True, 'old_commit': OLD, 'new_commit': NEW, 'projects': 12, 'members': 3399,
            'successful_projects': 10, 'known_warning_projects': 2, 'known_member_errors': 92,
            'dimension_skip_members': 53, 'unresolved_input_evidence_members': 39,
            'new_or_changed_member_errors': 0, 'changed_members': 0, 'bound_evidence_files': len(files),
            'measurement_sha256': sha(report_path), 'primary_check_sha256': sha(primary_path),
            'detail': str(detail), 'quantity_completion_claimed': False}
