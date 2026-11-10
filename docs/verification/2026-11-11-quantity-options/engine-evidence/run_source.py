"""Scratch runner: pytest a given backend source copy in an isolated fwqo- container pair. Not committed."""
import subprocess, sys, time, uuid, shutil
from pathlib import Path
src, out, label = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
tests = sys.argv[4:]
out.mkdir(parents=True, exist_ok=True)
img = subprocess.run(['docker','image','inspect','formwork-cad-backend:constraints-check-20261110','--format','{{.Id}}'],capture_output=True,text=True,check=True).stdout.strip()
dbimg = subprocess.run(['docker','image','inspect','postgis/postgis:17-3.5','--format','{{.Id}}'],capture_output=True,text=True,check=True).stdout.strip()
p = 'fwqo-engine-ba-' + label + '-' + uuid.uuid4().hex[:6]
net, db, t = p+'-net', p+'-db', p+'-test'
try:
    subprocess.run(['docker','network','create','--internal',net],check=True,capture_output=True)
    subprocess.run(['docker','run','-d','--rm','--pull','never','--name',db,'--network',net,'-e','POSTGRES_USER=postgres','-e','POSTGRES_PASSWORD=synthetic-only','-e','POSTGRES_DB=formwork_test_candidate',dbimg],check=True,capture_output=True)
    for _ in range(60):
        if subprocess.run(['docker','exec',db,'pg_isready','-h','127.0.0.1','-U','postgres'],capture_output=True).returncode==0: break
        time.sleep(1)
    time.sleep(2)
    cmd=['docker','run','--rm','--pull','never','--name',t,'--network',net,'--read-only','--tmpfs','/tmp','--tmpfs','/app/uploads',
         '--mount',f'type=bind,source={src},target=/app,readonly','--mount',f'type=bind,source={out},target=/proof','--workdir','/app',
         '-e',f'DATABASE_URL=postgresql+asyncpg://postgres:synthetic-only@{db}:5432/formwork_test_candidate','-e','REDIS_URL=redis://127.0.0.1:6379/0',
         '-e','UPLOAD_DIR=/app/uploads','-e','DEBUG=true','-e','JWT_SECRET_KEY=synthetic-isolated','-e','GEMINI_API_KEY=','-e','ANTHROPIC_API_KEY=','-e','OPENAI_API_KEY=',
         '-e','PYTHONDONTWRITEBYTECODE=1','--entrypoint','python',img,'-B','-m','pytest',*tests,'-q','-p','no:cacheprovider','--tb=short']
    r = subprocess.run(cmd, capture_output=True, text=True)
    (out/f'{label}.log').write_text(r.stdout + r.stderr)
    print(r.stdout[-1500:])
finally:
    subprocess.run(['docker','stop',t],capture_output=True); subprocess.run(['docker','stop',db],capture_output=True); subprocess.run(['docker','network','rm',net],capture_output=True)
