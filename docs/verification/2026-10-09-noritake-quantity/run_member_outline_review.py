"""Run only the member API regressions against the task-owned isolated database."""
from pathlib import Path
import json
import secrets
import subprocess
import sys

ROOT = Path('/home/syou/Projects/formwork-cad')
HERE = Path(__file__).resolve().parent
env = json.loads((HERE / 'environment.json').read_text())
assert env['network'] == 'formwork-noritake-1009-internal'
assert env['network_internal'] is True
label = sys.argv[1]
assert label in ('outline-position-red', 'outline-position-green')
args = ['docker', 'run', '--rm', '--name', 'formwork-outline-review-' + label,
        '--network', env['network'], '--read-only', '--tmpfs', '/tmp', '--entrypoint', 'python',
        '-v', str(ROOT / 'backend') + ':/repo/backend:ro',
        '-v', str(HERE) + ':/evidence', '-w', '/tmp',
        '-e', 'PYTHONPATH=/repo/backend',
        '-e', 'DATABASE_URL=postgresql://postgres@auditdb:5432/formwork_test_memberapi',
        '-e', 'DEBUG=false', '-e', 'REDIS_URL=redis://127.0.0.1:1/0',
        '-e', 'CORS_ORIGINS=http://test', '-e', 'JWT_SECRET_KEY=' + secrets.token_hex(32),
        '-e', 'PYTHONDONTWRITEBYTECODE=1', env['backend_image'],
        '-m', 'pytest', '-q', '-p', 'no:cacheprovider', '--tb=short', '-c', '/repo/backend/pytest.ini',
        '/repo/backend/tests/test_explicit_shape_confirmation.py']
if label.endswith('red'):
    args += ['-k', 'legacy_outline']
args += ['--junitxml=/evidence/' + label + '.junit.xml']
with (HERE / (label + '.log')).open('w') as out:
    result = subprocess.run(args, stdout=out, stderr=subprocess.STDOUT)
print(json.dumps({'label': label, 'exit_code': result.returncode,
                  'log': str(HERE / (label + '.log'))}))
raise SystemExit(result.returncode)
