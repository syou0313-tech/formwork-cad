import json, subprocess, sys, secrets
from pathlib import Path
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
e=json.loads((HERE/'environment.json').read_text())
stage=sys.argv[1]
assert stage in ('red','green')
assert not (HERE/f'nonrect-opening-{stage}.log').exists()
args=['docker','run','--rm','--name',f'formwork-noritake-1009-nonrect-{stage}',
'--network',e['network'],'--read-only','--tmpfs','/tmp','-w','/tmp',
'-v',f'{ROOT}/backend:/repo/backend:ro','-v',f'{HERE}:/evidence',
'-e','PYTHONPATH=/repo/backend','-e','PYTHONDONTWRITEBYTECODE=1',
'-e','DATABASE_URL=postgresql://postgres@auditdb:5432/formwork_test_memberapi',
'-e','JWT_SECRET_KEY='+secrets.token_hex(32),'-e','DEBUG=false','-e','REDIS_URL=redis://127.0.0.1:1/0',
'--entrypoint','python',e['backend_image'],'-m','pytest','-q','-p','no:cacheprovider',
'--tb=short','-c','/repo/backend/pytest.ini','/repo/backend/tests/test_concrete_geometry_adoption.py',
'-k','nonrectangular_opening',f'--junitxml=/evidence/nonrect-opening-{stage}.junit.xml']
with (HERE/f'nonrect-opening-{stage}.log').open('w') as f:
    result=subprocess.run(args,stdout=f,stderr=subprocess.STDOUT)
print(json.dumps({'stage':stage,'exit_code':result.returncode}))
print((HERE/f'nonrect-opening-{stage}.log').read_text()[-2500:])
