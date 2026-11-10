"""Disposable, internal-network DB regression runner. No production resources."""
from pathlib import Path
import json,subprocess,time,uuid,sys,hashlib
p=Path(__file__).resolve().parents[3];d=Path(__file__).resolve().parent
label=sys.argv[1] if len(sys.argv)>1 else "final"
assert label.isalnum()
name="fw-harness-"+uuid.uuid4().hex[:8];net=name+"-net";db=name+"-db"
files=[*sorted((p/"backend/src").rglob("*.py")),*sorted((p/"backend/tests").rglob("*.py"))]
hashes=lambda:{str(f.relative_to(p)):hashlib.sha256(f.read_bytes()).hexdigest() for f in files}
before=hashes()
subprocess.run(["docker","network","create","--internal",net],check=True,capture_output=True)
subprocess.run(["docker","run","-d","--rm","--pull","never","--name",db,"--network",net,"-e","POSTGRES_USER=postgres","-e","POSTGRES_PASSWORD=synthetic-only","-e","POSTGRES_DB=formwork_test_harness","postgis/postgis:17-3.5"],check=True,capture_output=True)
try:
 for _ in range(60):
  if subprocess.run(["docker","exec",db,"pg_isready","-U","postgres"],capture_output=True).returncode==0:break
  time.sleep(1)
 else:raise RuntimeError("db not ready")
 command=json.loads((d/"first-test-result.json").read_text())["command"]
 command[command.index("--network")+1]=net;command[command.index("--name")+1]=name+"-tests"
 for i,x in enumerate(command):
  if x.startswith("DATABASE_URL="):command[i]=f"DATABASE_URL=postgresql+asyncpg://postgres:synthetic-only@{db}:5432/formwork_test_harness"
 command.append("--tb=short")
 r=subprocess.run(command,capture_output=True,text=True,timeout=600);after=hashes()
 (d/f"{label}-test-output.txt").write_text(r.stdout+r.stderr)
 (d/f"{label}-test-result.json").write_text(json.dumps({"command":command,"exit_code":r.returncode,"source_unchanged":before==after,"sha256":after},indent=2))
 print(r.stdout+r.stderr);print("Source unchanged:",before==after)
finally:
 subprocess.run(["docker","stop",db],check=True,capture_output=True);subprocess.run(["docker","network","rm",net],check=True,capture_output=True)
raise SystemExit(r.returncode or (before!=after))
