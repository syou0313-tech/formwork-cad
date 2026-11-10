"""DB-free review regression and generated Python-to-TypeScript contract fixtures.
All source inspections are explicitly mocked synthetic snapshots. No original
source authentication, DB authorization, or actual model reading is claimed.
"""
from pathlib import Path
import subprocess,json,hashlib
p=Path(__file__).resolve().parents[3]
d=Path(__file__).resolve().parent
paths=[p/"backend/src/services/independent_reading_review.py",p/"backend/tests/test_independent_reading_adversarial.py",p/"backend/tests/test_independent_reading_review.py"]
sha=lambda:{str(f.relative_to(p)):hashlib.sha256(f.read_bytes()).hexdigest() for f in paths}
before=sha()
base=["docker","run","--rm","--pull","never","--network","none","--read-only","--tmpfs","/tmp","--mount",f"type=bind,source={p}/backend,target=/app,readonly","--workdir","/app"]
for value in ["DATABASE_URL=postgresql+asyncpg://none:none@127.0.0.1:1/unreachable","UPLOAD_DIR=/tmp/synthetic","DEBUG=true","JWT_SECRET_KEY=synthetic-only","GEMINI_API_KEY=","ANTHROPIC_API_KEY=","OPENAI_API_KEY=","PYTHONDONTWRITEBYTECODE=1"]:
 base.extend(["-e",value])
base.extend(["--entrypoint","python","formwork-cad-backend","-B","-c"])
names=["test_independent_reading_adversarial.py","test_independent_reading_review.py"]
code="import sys,shutil,pytest; sys.path.insert(0,'/app/tests'); names="+repr(names)+"; [shutil.copy('/app/tests/'+n,'/tmp/'+n) for n in names]; raise SystemExit(pytest.main(['/tmp/'+n for n in names]+['-q','-p','no:cacheprovider','--confcutdir=/tmp','--tb=short']))"
command=base+[code]
r=subprocess.run(command,capture_output=True,text=True,timeout=120)
after=sha()
(d/"independent-backend-final-output.txt").write_text(r.stdout+r.stderr)
(d/"independent-backend-final-result.json").write_text(json.dumps({"command":command,"exit_code":r.returncode,"source_unchanged":before==after,"sha_before":before,"sha_after":after},indent=2))
print(r.stdout+r.stderr)
print("Source unchanged:",before==after)
if r.returncode:
 raise SystemExit(r.returncode)
code = """import sys,json
sys.path.insert(0,'/app/tests')
from test_independent_reading_adversarial import _case,_service,_preview,_rebind
from copy import deepcopy
request,packet=_case()
for target,prefix in ((request,'c'),(packet,'r')):
 row=deepcopy(target['instances'][0])
 row.update(id=prefix+'-instance-other',entity_id='physical-B7-2')
 target['instances'].append(row)
_rebind(request,packet)
service,_=_service(request)
shared=_preview(service,packet)
service,_=_service(request)
absent=_preview(service,None)
print(json.dumps({'note':'Actual backend serializer; guarded inspections are explicitly mocked synthetic snapshots, not DB/source authentication.','shared':shared,'absent':absent},ensure_ascii=False,indent=2))
"""
generated=subprocess.run(base+[code],capture_output=True,text=True,timeout=120)
if generated.returncode:
 print(generated.stdout+generated.stderr)
 raise SystemExit(generated.returncode)
payload=json.loads(generated.stdout)
(d/"synthetic-backend-envelopes.json").write_text(json.dumps(payload,ensure_ascii=False,indent=2))
print("Generated synthetic backend contract fixture.")

