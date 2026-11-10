from pathlib import Path
import subprocess,time,uuid,json
p=Path(__file__).resolve().parents[3];d=Path(__file__).resolve().parent
name='fw-preflight-migration-'+uuid.uuid4().hex[:8];net=name+'-net';db=name+'-db'
results=[]
try:
 subprocess.run(['docker','network','create','--internal',net],check=True,capture_output=True)
 subprocess.run(['docker','run','-d','--rm','--pull','never','--name',db,'--network',net,'-e','POSTGRES_USER=postgres','-e','POSTGRES_PASSWORD=synthetic-only','-e','POSTGRES_DB=formwork_migration','postgis/postgis:17-3.5'],check=True,capture_output=True)
 for _ in range(60):
  if subprocess.run(['docker','exec',db,'pg_isready','-U','postgres'],capture_output=True).returncode==0:break
  time.sleep(1)
 else:raise RuntimeError('not ready')
 base=['docker','run','--rm','--pull','never','--network',net,'--read-only','--tmpfs','/tmp','--mount',f'type=bind,source={p}/backend,target=/app,readonly','--workdir','/app']
 for val in [f'DATABASE_URL=postgresql+asyncpg://postgres:synthetic-only@{db}:5432/formwork_migration','DEBUG=true','JWT_SECRET_KEY=synthetic-only','GEMINI_API_KEY=','ANTHROPIC_API_KEY=','OPENAI_API_KEY=','PYTHONDONTWRITEBYTECODE=1']:base+=['-e',val]
 for label,args in [('heads',['heads']),('upgrade',['upgrade','head']),('current',['current']),('downgrade',['downgrade','20261110_persistent_ai_budget']),('reupgrade',['upgrade','head']),('finalcurrent',['current'])]:
  r=subprocess.run(base+['--entrypoint','python','formwork-cad-backend','-B','-m','alembic',*args],text=True,capture_output=True,timeout=240)
  (d/f'migration-{label}.txt').write_text(r.stdout+r.stderr);results.append({'step':label,'exit_code':r.returncode})
  if r.returncode:break
 (d/'migration-result.json').write_text(json.dumps(results,indent=2));print(json.dumps(results))
finally:
 subprocess.run(['docker','stop',db],capture_output=True)
 subprocess.run(['docker','network','rm',net],capture_output=True)
raise SystemExit(any(x['exit_code'] for x in results))
