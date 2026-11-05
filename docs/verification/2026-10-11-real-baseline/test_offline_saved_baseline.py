"""Execute the unchanged comparison against a frozen read-only DB export."""
import asyncio
from dataclasses import asdict
import hashlib
import importlib.util
import json
import os
from pathlib import Path


def test_original_saved_baseline_comparison(tmp_path):
    assert os.environ['FORMWORK_BASELINE_RECALC']=='0'
    assert os.environ['FORMWORK_BASELINE_UPDATE']=='0'
    snapshot_path=Path('/input/live-readonly-snapshot.json')
    snapshot=json.loads(snapshot_path.read_text())
    assert snapshot['status']=='READ_OK'
    assert snapshot['transaction']['read_only']=='on'
    assert snapshot['saved_member_data_unchanged']
    assert snapshot['rows'], 'Missing target cannot satisfy the comparison'
    for name, expected in snapshot['source_hashes'].items():
        source=Path('/app')/Path(name).relative_to('backend')
        assert hashlib.sha256(source.read_bytes()).hexdigest()==expected
    spec=importlib.util.spec_from_file_location('original_baseline', '/app/tests/test_baseline_snapshot.py')
    original=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(original)
    rows=[original.MemberQuantity(**row) for row in snapshot['rows']]
    calls=[]
    async def frozen_read(*, recalc):
        assert recalc is False
        calls.append(recalc)
        return rows
    original._load_current_quantities=frozen_read
    result_dir=Path('/results')
    try:
        asyncio.run(original.TestCurrentQuantitiesMatchBaseline().test_no_unintended_quantity_drift(tmp_path))
    finally:
        assert calls==[False]
        diff=original.diff_snapshots(tmp_path/'baseline_stripped.csv',tmp_path/'current.csv')
        result=asdict(diff)
        result.update(status='FAIL' if diff.has_diff else 'PASS',has_diff=diff.has_diff,
            total_delta_m2=diff.total_delta,member_count=len(rows),recalculated=False,
            baseline_updated=False,comparison_body_unchanged=True,network='none',
            source_hashes=snapshot['source_hashes'],
            snapshot_sha256=hashlib.sha256(snapshot_path.read_bytes()).hexdigest(),
            export_finished_at_utc=snapshot['finished_at_utc'])
        (result_dir/'comparison-result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
        for name in ('baseline_stripped.csv','current.csv'):
            (result_dir/name).write_bytes((tmp_path/name).read_bytes())
