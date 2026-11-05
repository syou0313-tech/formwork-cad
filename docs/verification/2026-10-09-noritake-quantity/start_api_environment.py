"""Start the normal HTTP API and Celery on the task database only."""
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
NETWORK = 'formwork-noritake-1009-internal'
OUTPUT = Path('/mnt/c/Users/syou/OneDrive/画像/ドキュメント/ChatGPT/claude環境で作業/output/noritake-20261009')


def run(*args):
    return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT).strip()


def main():
    if (HERE / 'api-environment.json').exists():
        raise SystemExit('Existing environment must not be overwritten')
    assert run('docker', 'network', 'inspect', NETWORK, '--format', '{{.Internal}}') == 'true'
    names = ['formwork-noritake-1009-api', 'formwork-noritake-1009-worker', 'formwork-noritake-1009-redis']
    existing = run('docker', 'ps', '-a', '--format', '{{.Names}}').splitlines()
    assert not set(names) & set(existing)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    image = json.loads((HERE / 'environment.json').read_text())['backend_image']
    redis_image = run('docker', 'inspect', 'formwork-redis-dev', '--format', '{{.Image}}')
    env = ['-e', 'DATABASE_URL=postgresql+asyncpg://postgres@auditdb:5432/formwork_test_noritake_e2e',
           '-e', 'REDIS_URL=redis://auditredis:6379/0', '-e', 'DEBUG=true',
           '-e', 'AI_PROVIDER=gemini', '-e', 'GEMINI_API_KEY=', '-e', 'ANTHROPIC_API_KEY=',
           '-e', 'PYTHONPATH=/repo/backend', '-e', 'PYTHONDONTWRITEBYTECODE=1', '-e', 'UPLOAD_DIR=/uploads']
    base = ['--network', NETWORK, '--read-only', '--tmpfs', '/tmp:rw,nosuid,nodev,size=512m',
            '-w', '/tmp', '-v', f'{ROOT / "backend"}:/repo/backend:ro', *env]
    migrate = ('from alembic.config import Config; from alembic import command; '
               'c=Config("/repo/backend/alembic.ini"); '
               'c.set_main_option("script_location", "/repo/backend/alembic"); command.upgrade(c,"head")')
    migration = run('docker', 'run', '--rm', *base, '--entrypoint', 'python', image, '-c', migrate)
    (HERE / 'api-migration.log').write_text(migration + '\n')
    volume = 'formwork-noritake-1009-uploads'
    run('docker', 'volume', 'create', volume)
    run('docker', 'run', '-d', '--name', names[2], '--network', NETWORK, '--network-alias', 'auditredis', redis_image)
    shared = [*base, '-v', f'{volume}:/uploads', '-v', f'{OUTPUT}:/audit-output:rw']
    run('docker', 'run', '-d', '--name', names[0], '--network-alias', 'auditapi', *shared,
        '--entrypoint', 'python', image, '-m', 'uvicorn', 'src.main:app', '--host', '0.0.0.0', '--port', '8000')
    run('docker', 'run', '-d', '--name', names[1], *shared, '--entrypoint', 'celery', image,
        '-A', 'src.celery_app', 'worker', '--concurrency=1', '--loglevel=INFO')
    result = {'created_at_utc': datetime.now(timezone.utc).isoformat(), 'containers': names,
              'network': NETWORK, 'published_ports': [], 'upload_volume': volume,
              'backend_image': image, 'database': 'formwork_test_noritake_e2e',
              'real_project_database_used': False, 'external_ai_requests': False}
    (HERE / 'api-environment.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result))


if __name__ == '__main__':
    main()
