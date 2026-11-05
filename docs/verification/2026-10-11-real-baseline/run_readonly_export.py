from datetime import datetime,timezone
import hashlib,json,subprocess
from pathlib import Path
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
OUT=Path('/mnt/c/Users/syou/OneDrive/画像/ドキュメント/ChatGPT/claude環境で作業/output/baseline-20261011')
OUT.mkdir(exist_ok=True)
target=OUT/'live-readonly-snapshot.json'
assert not target.exists()
metadata=json.loads(subprocess.check_output(['docker','inspect','formwork-backend-dev','--format',
 '{"image":{{json .Image}},"status":{{json .State.Status}},"mounts":{{json .Mounts}}}'],text=True))
assert metadata['status']=='running'
assert any(m['Type']=='bind' and m['Source']==str(ROOT/'backend') and m['Destination']=='/app' for m in metadata['mounts'])
files=['backend/tests/test_baseline_snapshot.py','backend/scripts/quantity_snapshot.py',
       'backend/scripts/quantity_diff.py','backend/tests/golden/baseline_uacj_2f_snapshot.csv']
before={p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in files}
result=subprocess.run(['docker','exec','-i','-e','PYTHONDONTWRITEBYTECODE=1','formwork-backend-dev','python','-'],
 input=(HERE/'read_baseline_quantities.py').read_text(),capture_output=True,text=True,timeout=90)
lines=[line for line in result.stdout.splitlines() if line.startswith('{')]
if result.returncode or not lines:
    detail=json.loads(lines[-1]) if lines else {}
    diagnostic={'exit_code':result.returncode,'error_type':detail.get('error_type'),'stage':detail.get('stage'),'error_chain':detail.get('error_chain'),'raw_output_withheld':True}
    (HERE/'read-only-export-error3.json').write_text(json.dumps(diagnostic))
    print(json.dumps(diagnostic),flush=True)
    raise RuntimeError('Read-only export failed; raw output withheld')
snapshot=json.loads(lines[-1])
assert snapshot['status'] in ('READ_OK','TARGET_MISSING')
after={p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in files}
assert before==after
snapshot['source_hashes']=before
snapshot['source_unchanged']=True
target.write_text(json.dumps(snapshot,ensure_ascii=False,indent=2)+'\n')
record={'checked_at_utc':datetime.now(timezone.utc).isoformat(),'status':snapshot['status'],
 'project_exists':snapshot['project_exists'],'exported_member_count':len(snapshot.get('rows',[])),
 'transaction':snapshot['transaction'],'saved_member_data_unchanged':snapshot['saved_member_data_unchanged'],
 'source_hashes':before,'source_unchanged':True,'backend_image':metadata['image'],
 'recalculated':False,'baseline_updated':False,'private_snapshot':str(target)}
(HERE/'read-only-export.json').write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({k:v for k,v in record.items() if k not in ('source_hashes','private_snapshot')},ensure_ascii=False))
