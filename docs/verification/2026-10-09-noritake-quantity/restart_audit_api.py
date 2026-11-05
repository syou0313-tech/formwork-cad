"""Reload only the isolated audit services; suppress parameter logging of audit credentials."""
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OUTPUT = Path('/mnt/c/Users/syou/OneDrive/画像/ドキュメント/ChatGPT/claude環境で作業/output/noritake-20261009')
NETWORK = 'formwork-noritake-1009-internal'


def run(*args):
    return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT).strip()


assert run('docker', 'network', 'inspect', NETWORK, '--format', '{{.Internal}}') == 'true'
image = json.loads((HERE / 'environment.json').read_text())['backend_image']
base = ['--network', NETWORK, '--read-only', '--tmpfs', '/tmp:rw,nosuid,nodev,size=512m',
        '-w', '/tmp', '-v', f'{ROOT / "backend"}:/repo/backend:ro',
        '-v', 'formwork-noritake-1009-uploads:/uploads', '-v', f'{OUTPUT}:/audit-output:rw',
        '-e', 'DATABASE_URL=postgresql+asyncpg://postgres@auditdb:5432/formwork_test_noritake_e2e',
        '-e', 'REDIS_URL=redis://auditredis:6379/0', '-e', 'DEBUG=true', '-e', 'AI_PROVIDER=gemini',
        '-e', 'GEMINI_API_KEY=', '-e', 'ANTHROPIC_API_KEY=', '-e', 'PYTHONPATH=/repo/backend',
        '-e', 'PYTHONDONTWRITEBYTECODE=1', '-e', 'UPLOAD_DIR=/uploads']
prefix = 'from src.db.session import engine,heavy_engine; engine.echo=False; heavy_engine.echo=False; '
commands = {
    'api': prefix + 'import uvicorn; uvicorn.run("src.main:app",host="0.0.0.0",port=8000)',
    'worker': prefix + 'from src.celery_app import celery_app; celery_app.worker_main(["worker","--concurrency=1","--loglevel=WARNING"])',
}
for suffix, code in commands.items():
    name = f'formwork-noritake-1009-{suffix}'
    connected = json.loads(run('docker', 'inspect', name, '--format', '{{json .NetworkSettings.Networks}}'))
    assert set(connected) == {NETWORK}
    run('docker', 'stop', '-t', '30', name)
    run('docker', 'rm', name)
    alias = ['--network-alias', 'auditapi'] if suffix == 'api' else []
    run('docker', 'run', '-d', '--name', name, *alias, *base, '--entrypoint', 'python', image, '-c', code)
stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')
(HERE / f'api-reload-{stamp}.json').write_text(json.dumps({
    'at_utc':stamp, 'services':list(commands), 'main_runtime_modified':False,
    'sql_parameter_logging':False, 'image':image}, indent=2)+'\n')
print('Isolated audit API and worker reloaded')
