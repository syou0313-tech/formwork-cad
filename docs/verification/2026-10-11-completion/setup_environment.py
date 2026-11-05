"""Create only task-owned isolated verification services, without production credentials."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import time

ROOT = Path('/home/syou/Projects/formwork-cad')
HERE = Path(__file__).resolve().parent
NETWORK = 'formwork-completion-1011-internal'
DB = 'formwork-completion-1011-db'


def run(*args):
    return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT).strip()


def main():
    marker = HERE / 'environment.json'
    if marker.exists():
        raise SystemExit('Existing environment evidence must not be overwritten')
    containers = run('docker', 'ps', '-a', '--format', '{{.Names}}').splitlines()
    networks = run('docker', 'network', 'ls', '--format', '{{.Name}}').splitlines()
    if DB in containers or NETWORK in networks:
        raise SystemExit('Task resource name is already in use')
    before = {}
    for folder in ('backend/src', 'backend/tests', 'backend/scripts', 'frontend/src'):
        for path in (ROOT / folder).rglob('*'):
            if path.is_file() and not any(p in ('__pycache__', '.pytest_cache') for p in path.parts) and path.suffix not in ('.pyc', '.pyo'):
                before[str(path.relative_to(ROOT))] = hashlib.sha256(path.read_bytes()).hexdigest()
    (HERE / 'source-before.json').write_text(json.dumps(before, indent=2) + '\n')
    (HERE / 'git-status-before.txt').write_text(run('git', '-C', str(ROOT), 'status', '--short', '--branch') + '\n')
    database_image = run('docker', 'inspect', 'formwork-db-dev', '--format', '{{.Image}}')
    backend_image = run('docker', 'inspect', 'formwork-backend-dev', '--format', '{{.Image}}')
    run('docker', 'network', 'create', '--label', 'codex.audit=completion-20261011', '--internal', NETWORK)
    run('docker', 'run', '-d', '--label', 'codex.audit=completion-20261011', '--name', DB, '--network', NETWORK, '--network-alias', 'auditdb',
        '--shm-size', '512m', '-e', 'POSTGRES_HOST_AUTH_METHOD=trust', database_image)
    for _ in range(45):
        check = subprocess.run(['docker', 'exec', DB, 'pg_isready', '-h', '127.0.0.1', '-U', 'postgres'], capture_output=True)
        if check.returncode == 0:
            break
        time.sleep(1)
    else:
        raise RuntimeError('Task database did not become ready')
    for database in ('formwork_uacj_clone', 'formwork_test_current', 'formwork_test_noritake_e2e'):
        run('docker', 'exec', DB, 'createdb', '-U', 'postgres', database)
        run('docker', 'exec', DB, 'psql', '-U', 'postgres', '-d', database, '-v', 'ON_ERROR_STOP=1',
            '-c', 'CREATE EXTENSION postgis; CREATE EXTENSION postgis_sfcgal;')
    evidence = {'created_at_utc': datetime.now(timezone.utc).isoformat(), 'network': NETWORK,
                'network_internal': True, 'database_container': DB, 'database_image': database_image,
                'backend_image': backend_image, 'published_ports': [], 'actual_project_database_used': False,
                'source_before_count': len(before)}
    marker.write_text(json.dumps(evidence, indent=2) + '\n')
    print(json.dumps(evidence))


if __name__ == '__main__':
    main()
