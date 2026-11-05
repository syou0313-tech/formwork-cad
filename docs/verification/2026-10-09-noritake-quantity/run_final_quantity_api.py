"""Re-run the four independently audited drawing cases against the isolated normal API."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OUTPUT = Path('/mnt/c/Users/syou/OneDrive/画像/ドキュメント/ChatGPT/claude環境で作業/output/noritake-20261009')
CASES = [
    ('foundation-eight-design-preliminary', 'foundation-eight-design'),
    ('foundation-eight-shop-preliminary', 'foundation-eight-shop'),
    ('foundation-main-partition-design', 'foundation-main-partition-design'),
    ('foundation-main-partition-shop', 'foundation-main-partition-shop'),
]

def sources():
    return {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
            for base in ('backend/src', 'backend/tests')
            for p in sorted((ROOT/base).rglob('*.py'))}

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--run-id', required=True)
    args = parser.parse_args()
    assert args.run_id.replace('-', '').isalnum()
    target = OUTPUT/'results'/f'final-api-{args.run_id}-summary.json'
    assert not target.exists()
    network = json.loads(subprocess.check_output(
        ['docker', 'inspect', 'formwork-noritake-1009-api', '--format', '{{json .NetworkSettings.Networks}}'], text=True))
    assert set(network) == {'formwork-noritake-1009-internal'}
    before = sources()
    summary = {'started_at_utc':datetime.now(timezone.utc).isoformat(), 'cases':[], 'source_before':before}
    try:
        for case, result in CASES:
            filename = f'{result}-{args.run_id}.json'
            assert not (OUTPUT/'results'/filename).exists()
            command = ['docker', 'exec', 'formwork-noritake-1009-api', 'python',
                '/repo/backend/scripts/verify_noritake_quantities.py', '--case',
                f'/audit-output/cases/{case}.json', '--output', f'/audit-output/results/{filename}']
            with (OUTPUT/'results'/f'{result}-{args.run_id}.log').open('w') as stream:
                run = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT, timeout=1200)
            record = json.loads((OUTPUT/'results'/filename).read_text())
            row = {'filename':filename, 'exit_code':run.returncode, 'status':record['status'],
                'comparisons':len(record.get('comparisons',[])),
                'failed_comparisons':[c for c in record.get('comparisons',[]) if not c['passed']],
                'scope_codes':sorted({i['code'] for i in record.get('calculation_scope',{}).get('issues',[])})}
            summary['cases'].append(row)
            print(json.dumps(row, ensure_ascii=False), flush=True)
            assert run.returncode == 0 and record['status'] == 'PASS', row
        summary['status'] = 'PASS'
    finally:
        after = sources()
        summary['source_after'] = after
        summary['source_changed'] = sorted(set(before)^set(after) | {p for p in set(before)&set(after) if before[p]!=after[p]})
        summary['finished_at_utc'] = datetime.now(timezone.utc).isoformat()
        if summary['source_changed']:
            summary['status'] = 'SOURCE_CHANGED'
        target.write_text(json.dumps(summary, ensure_ascii=False, indent=2)+'\n')
    assert summary['status'] == 'PASS'
    print(json.dumps({'status':summary['status'], 'comparisons':sum(c['comparisons'] for c in summary['cases']),
                      'summary':str(target)}, ensure_ascii=False), flush=True)

if __name__ == '__main__':
    main()
