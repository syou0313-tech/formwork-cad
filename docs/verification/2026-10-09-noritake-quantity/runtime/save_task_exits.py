import json, subprocess
from pathlib import Path
HERE=Path(__file__).resolve().parent
plan=json.loads(sorted(HERE.glob('cleanup-dry-run-*.json'))[-1].read_text())['plan']
rows=[]
for row in plan['containers']:
    if row['status']=='running':
        continue
    result=subprocess.check_output(['docker','inspect',row['id'],'--format',
      '{"status":{{json .State.Status}},"exit_code":{{.State.ExitCode}},"oom_killed":{{.State.OOMKilled}},"finished_at":{{json .State.FinishedAt}}}'],text=True)
    rows.append({'name':row['name'],**json.loads(result)})
target=HERE/'preserved-test-exits.json'
assert not target.exists()
target.write_text(json.dumps({'test_exits':rows,'detailed_assertions_retained_in_junit_and_logs':True},indent=2)+'\n')
print(json.dumps({'preserved_exits':len(rows),'oom_killed':sum(r['oom_killed'] for r in rows)}))
