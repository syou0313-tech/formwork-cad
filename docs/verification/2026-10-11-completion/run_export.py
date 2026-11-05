from pathlib import Path
import base64,hashlib,json,subprocess
HERE=Path(__file__).resolve().parent
OUT=Path('/mnt/c/Users/syou/OneDrive/画像/ドキュメント/ChatGPT/claude環境で作業/output/completion-20261011')
OUT.mkdir(exist_ok=True)
target=OUT/'uacj-source.json'
assert not target.exists()
r=subprocess.run(['docker','exec','-i','-e','PYTHONDONTWRITEBYTECODE=1','formwork-backend-dev','python','-'],
 input=(HERE/'export_project.py').read_text(),capture_output=True,text=True,timeout=120)
lines=[line for line in r.stdout.splitlines() if line.startswith('{')]
data=json.loads(lines[-1]) if lines else {'status':'NO_OUTPUT'}
if r.returncode or data['status']!='READ_OK':
    print(json.dumps({k:v for k,v in data.items() if k in ('status','type','sqlstate')}))
    raise RuntimeError('Source read failed; raw output withheld')
target.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
for table,item in data['tables'].items():
    (OUT/(table+'.csv')).write_bytes(base64.b64decode(item['csv_base64']))
record={k:v for k,v in data.items() if k not in ('tables','source_database_user','identity','triggers')}
record['tables']={table:{k:v for k,v in item.items() if k!='csv_base64'} for table,item in data['tables'].items()}
record['private_export_path']=str(target)
record['snapshot_sha256']=hashlib.sha256(target.read_bytes()).hexdigest()
(HERE/'source-export.json').write_text(json.dumps(record,indent=2)+'\n')
cmd=['docker','exec','-e','PGOPTIONS=-c default_transaction_read_only=on','formwork-db-dev',
 'pg_dump','--schema-only','--no-owner','--no-privileges','-U',data['source_database_user'],'-d',data['source_database']]
r=subprocess.run(cmd,capture_output=True,timeout=90)
assert r.returncode==0, 'Schema-only export failed; raw output withheld'
assert b'CREATE TABLE public.members' in r.stdout
(OUT/'source-schema.sql').write_bytes(r.stdout)
(HERE/'schema-export.json').write_text(json.dumps({'sha256':hashlib.sha256(r.stdout).hexdigest(),
 'bytes':len(r.stdout),'data_rows_included':False,'source_read_only':True},indent=2)+'\n')
print(json.dumps({'status':'READ_OK','tables':{t:v['count'] for t,v in data['tables'].items()},
 'source_unchanged':data['source_tables_unchanged'],'schema_bytes':len(r.stdout)}))
