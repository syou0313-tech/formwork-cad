"""Full backend tests on the image built from the pinned Dockerfile (constraints.txt), isolated and offline.

Adapted copy of ../2026-11-10-trial-live-recovery/run_full_backend_fixed.py. The source under test is the
working tree (it now contains constraints.txt and tests/test_dependency_pins.py), copied to a frozen
directory first. Only IMAGE, the source location, FILES and the container prefix differ.
"""
from pathlib import Path
import datetime
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
FIXED = ROOT / 'backend'
IMAGE = 'formwork-cad-backend:constraints-check-20261110'
DIRECTORIES = ('src', 'tests', 'alembic', 'scripts')
FILES = ('pytest.ini', 'pyproject.toml', 'alembic.ini', 'requirements.txt', 'constraints.txt', 'Dockerfile', 'entrypoint.sh')
REPO_FILES = ('docker-compose.prod.yml', '.env.prod.example', 'docs/production-deploy.md', 'scripts/db_backup.sh')
LABEL = sys.argv[1] if len(sys.argv) > 1 else 'full'
SELECTED = sys.argv[2:] or ['tests']
assert LABEL.replace('-', '').isalnum()
assert all(item == 'tests' or item.startswith('tests/test_') and '..' not in item for item in SELECTED)


def run(args, **kwargs):
    return subprocess.run(args, check=True, capture_output=True, text=True, **kwargs).stdout.strip()


def hashes(root):
    paths = [root / name for name in FILES]
    paths += [p for name in DIRECTORIES for p in (root / name).rglob('*')
              if p.is_file() and '__pycache__' not in p.parts and p.suffix != '.pyc']
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(paths)}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    image_id = run(['docker', 'image', 'inspect', IMAGE, '--format', '{{.Id}}'])
    db_image_id = run(['docker', 'image', 'inspect', 'postgis/postgis:17-3.5', '--format', '{{.Id}}'])
    original = hashes(FIXED)
    assert original == hashes(ROOT / 'backend'), 'Fixed and current source differ before tests'
    workspace = Path(tempfile.mkdtemp(prefix='fwrecov-pins-full-'))
    frozen = workspace / 'backend'
    frozen.mkdir()
    for name in DIRECTORIES:
        shutil.copytree(FIXED / name, frozen / name, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    for name in FILES:
        shutil.copy2(FIXED / name, frozen / name)
    (frozen / 'uploads').mkdir()
    repo_contract = workspace / 'repo-contract'
    repo_hashes = {}
    for name in REPO_FILES:
        target = repo_contract / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, target)
        repo_hashes[name] = hashlib.sha256(target.read_bytes()).hexdigest()
    prefix = 'fwrecov-pins-full-' + uuid.uuid4().hex[:10]
    network, db_name, test_name = prefix + '-net', prefix + '-db', prefix + '-test'
    made_network = made_db = False
    report = dict(started_at_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                  image_tag=IMAGE, image_id=image_id, db_image_id=db_image_id,
                  fixed_path=str(FIXED), frozen_path=str(frozen), source_hashes=original,
                  repo_contract_hashes=repo_hashes, real_ai_requests=0,
                  production_services_touched=False, containers=[db_name, test_name], network=network)
    log_path = OUT / f'backend-{LABEL}.log'
    try:
        run(['docker', 'network', 'create', '--internal', network])
        made_network = True
        report['network_internal'] = run(['docker', 'network', 'inspect', network, '--format', '{{.Internal}}']) == 'true'
        assert report['network_internal']
        run(['docker', 'run', '-d', '--rm', '--pull', 'never', '--name', db_name,
             '--network', network, '-e', 'POSTGRES_USER=postgres', '-e', 'POSTGRES_PASSWORD=synthetic-only',
             '-e', 'POSTGRES_DB=formwork_test_candidate', db_image_id])
        made_db = True
        for _ in range(60):
            ready = subprocess.run(['docker', 'exec', db_name, 'pg_isready', '-h', '127.0.0.1', '-U', 'postgres'], capture_output=True)
            if ready.returncode == 0:
                break
            time.sleep(1)
        else:
            raise RuntimeError('Disposable DB was not ready')
        cmd = ['docker', 'run', '--rm', '--pull', 'never', '--name', test_name, '--network', network,
               '--read-only', '--tmpfs', '/tmp', '--tmpfs', '/app/uploads',
               '--mount', f'type=bind,source={frozen},target=/app,readonly',
               '--mount', f'type=bind,source={repo_contract},target=/repo,readonly',
               '--mount', f'type=bind,source={OUT},target=/proof', '--workdir', '/app']
        for value in (f'DATABASE_URL=postgresql+asyncpg://postgres:synthetic-only@{db_name}:5432/formwork_test_candidate',
                      'REDIS_URL=redis://127.0.0.1:6379/0', 'UPLOAD_DIR=/app/uploads', 'DEBUG=true',
                      'JWT_SECRET_KEY=synthetic-isolated-candidate-testing-only',
                      'GEMINI_API_KEY=', 'ANTHROPIC_API_KEY=', 'OPENAI_API_KEY=', 'SENTRY_DSN=',
                      'LOCAL_TRIAL_LIVE_ENABLED=false', 'LOCAL_TRIAL_ENV_ORGANIZATION_ID=',
                      'PYTHONDONTWRITEBYTECODE=1'):
            cmd += ['-e', value]
        cmd += ['--entrypoint', 'python', image_id, '-B', '-m', 'pytest', *SELECTED, '-q', '-ra',
                '-p', 'no:cacheprovider', '--tb=short', f'--junitxml=/proof/backend-{LABEL}-junit.xml']
        report['command'] = cmd
        print(json.dumps({'event': 'started', 'image_id': image_id, 'source_files': len(original),
                          'network_internal': True, 'log': str(log_path)}), flush=True)
        start = time.monotonic()
        last_report = start
        with log_path.open('w') as log:
            process = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, text=True)
            while process.poll() is None:
                time.sleep(5)
                now = time.monotonic()
                if now - last_report >= 60:
                    print(json.dumps({'event': 'running', 'seconds': round(now - start),
                                      'log_bytes': log_path.stat().st_size}), flush=True)
                    last_report = now
                if now - start > 5400:
                    raise TimeoutError('Full backend verification exceeded 90 minutes')
        report['exit_code'] = process.returncode
        report['seconds'] = round(time.monotonic() - start, 2)
        junit = OUT / f'backend-{LABEL}-junit.xml'
        if junit.exists():
            root = ET.parse(junit).getroot()
            report['test_suites'] = [dict(suite.attrib) for suite in root.iter('testsuite')]
        report['fixed_unchanged'] = original == hashes(FIXED)
        report['frozen_unchanged'] = original == hashes(frozen)
        report['current_matches_fixed'] = original == hashes(ROOT / 'backend')
        report['repo_contract_unchanged'] = all(hashlib.sha256((ROOT / n).read_bytes()).hexdigest() == s for n, s in repo_hashes.items())
        report['image_tag_still_matches'] = run(['docker', 'image', 'inspect', IMAGE, '--format', '{{.Id}}']) == image_id
    except Exception as error:
        report['error'] = f'{type(error).__name__}: {error}'
        raise
    finally:
        subprocess.run(['docker', 'stop', test_name], capture_output=True, timeout=30)
        if made_db:
            subprocess.run(['docker', 'stop', db_name], capture_output=True, timeout=30)
        if made_network:
            subprocess.run(['docker', 'network', 'rm', network], capture_output=True, timeout=30)
        names = set(run(['docker', 'ps', '-a', '--format', '{{.Names}}']).splitlines())
        nets = set(run(['docker', 'network', 'ls', '--format', '{{.Name}}']).splitlines())
        report['owned_services_removed'] = db_name not in names and test_name not in names and network not in nets
        report['finished_at_utc'] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        (OUT / f'backend-{LABEL}-result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({k: v for k, v in report.items() if k not in ('source_hashes', 'command', 'repo_contract_hashes')}, ensure_ascii=False), flush=True)
    return report.get('exit_code', 1) or not all(report.get(k) for k in ('fixed_unchanged', 'frozen_unchanged', 'current_matches_fixed', 'repo_contract_unchanged', 'image_tag_still_matches', 'owned_services_removed'))


if __name__ == '__main__':
    raise SystemExit(main())
