from pathlib import Path
import json,os,subprocess,sys,time
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
MODE=sys.argv[1];assert MODE in ('clone','noritake')
DB='formwork_uacj_clone' if MODE=='clone' else 'formwork_test_noritake_e2e'
INDEX=0 if MODE=='clone' else 1
c=json.loads((HERE/'environment.json').read_text());NETWORK=c['network']
OUT=Path(json.loads((HERE/'source-export.json').read_text())['private_export_path']).parent
names=['formwork-completion-1011-'+MODE+'-api','formwork-completion-1011-'+MODE+'-worker']
def run(*args):return subprocess.check_output(args,text=True,stderr=subprocess.STDOUT).strip()
assert run('docker','network','inspect',NETWORK,'--format','{{.Internal}}')=='true'
existing=run('docker','ps','-a','--format','{{.Names}}').splitlines()
assert not set(names)&set(existing)
redis='formwork-completion-1011-redis'
if redis not in existing:
    redis_image=run('docker','inspect','formwork-redis-dev','--format','{{.Image}}')
    run('docker','run','-d','--name',redis,'--label','codex.audit=completion-20261011','--network',NETWORK,
        '--network-alias','auditredis',redis_image,'redis-server','--save','','--appendonly','no')
else:
    assert run('docker','inspect',redis,'--format','{{index .Config.Labels "codex.audit"}}')=='completion-20261011'
env=['-e','DATABASE_URL=postgresql+asyncpg://postgres@auditdb:5432/'+DB,
 '-e','REDIS_URL=redis://auditredis:6379/'+str(INDEX),'-e','DEBUG=true',
 '-e','PYTHONPATH=/repo/backend','-e','PYTHONDONTWRITEBYTECODE=1',
 '-e','ANTHROPIC_API_KEY=','-e','GEMINI_API_KEY=','-e','UPLOAD_DIR=/tmp/uploads']
base=['--network',NETWORK,'--read-only','--tmpfs','/tmp:rw,nosuid,nodev,size=512m',
 '--user',str(os.getuid())+':'+str(os.getgid()),'--cap-drop','ALL','--security-opt','no-new-privileges',
 '-w','/tmp','-v',str(ROOT/'backend')+':/repo/backend:ro','-v',str(OUT)+':/audit-output:rw',
 '-v',str(HERE)+':/evidence:ro',*env]
if MODE=='noritake':
    code='from alembic.config import Config; from alembic import command; c=Config("/repo/backend/alembic.ini"); c.set_main_option("script_location","/repo/backend/alembic"); command.upgrade(c,"head")'
    r=subprocess.run(['docker','run','--rm',*base,'--entrypoint','python',c['backend_image'],'-c',code],capture_output=True,text=True,timeout=90)
    (HERE/'noritake-migration.log').write_text(r.stdout+r.stderr)
    assert r.returncode==0,'Isolated migrations failed'
prefix='from src.db.session import engine,heavy_engine; engine.echo=False; heavy_engine.echo=False; '
api=prefix+'import uvicorn; uvicorn.run("src.main:app",host="0.0.0.0",port=8000)'
worker=prefix+'from src.celery_app import celery_app; celery_app.worker_main(["worker","--concurrency=1","--loglevel=WARNING"])'
for name,code in zip(names,[api,worker]):
    alias=['--network-alias','cloneapi' if MODE=='clone' else 'auditapi'] if name==names[0] else []
    run('docker','run','-d','--name',name,'--label','codex.audit=completion-20261011',*alias,*base,
        '--entrypoint','python',c['backend_image'],'-c',code)
record={'containers':names,'network':NETWORK,'database':DB,'redis_database':INDEX,'published_ports':[],
        'source_database_modified':False,'image':c['backend_image']}
(HERE/(MODE+'-api-environment.json')).write_text(json.dumps(record,indent=2)+'\n')
probe='import urllib.request; r=urllib.request.urlopen("http://127.0.0.1:8000/api/health"); print(r.status)'
for _ in range(30):
    r=subprocess.run(['docker','exec',names[0],'python','-c',probe],capture_output=True,text=True)
    if r.returncode==0:break
    time.sleep(1)
else:raise RuntimeError('Isolated API health failed')
print(json.dumps(record))
