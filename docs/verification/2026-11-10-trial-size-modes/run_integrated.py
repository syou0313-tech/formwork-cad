"""Run phase4, phase3 and phase2 regression in a disposable internal PostGIS network."""
from pathlib import Path
import json,subprocess,time,uuid,sys,hashlib
p=Path(__file__).resolve().parents[3];d=Path(__file__).resolve().parent
label=sys.argv[1] if len(sys.argv)>1 else "final"
assert label.isalnum()
name="fw-trial-size-"+uuid.uuid4().hex[:8];net=name+"-net";db=name+"-db";test=name+"-tests"
files=lambda:sorted((p/"backend/src").rglob("*.py"))+sorted((p/"backend/tests").rglob("*.py"))
hashes=lambda:{str(f.relative_to(p)):hashlib.sha256(f.read_bytes()).hexdigest() for f in files()}
before=hashes();made_net=False;made_db=False
try:
 subprocess.run(["docker","network","create","--internal",net],check=True,capture_output=True);made_net=True
 subprocess.run(["docker","run","-d","--rm","--pull","never","--name",db,"--network",net,"-e","POSTGRES_USER=postgres","-e","POSTGRES_PASSWORD=synthetic-only","-e","POSTGRES_DB=formwork_test_prompts","postgis/postgis:17-3.5"],check=True,capture_output=True);made_db=True
 for _ in range(60):
  if subprocess.run(["docker","exec",db,"pg_isready","-U","postgres"],capture_output=True).returncode==0:break
  time.sleep(1)
 else:raise RuntimeError("db not ready")
 command=["docker","run","--rm","--pull","never","--network",net,"--read-only","--tmpfs","/tmp","--name",test,"--mount",f"type=bind,source={p}/backend,target=/app,readonly","--workdir","/app"]
 for value in [f"DATABASE_URL=postgresql+asyncpg://postgres:synthetic-only@{db}:5432/formwork_test_prompts","UPLOAD_DIR=/tmp/stage-prompts","DEBUG=true","JWT_SECRET_KEY=synthetic-only","GEMINI_API_KEY=","ANTHROPIC_API_KEY=","OPENAI_API_KEY=","PYTHONDONTWRITEBYTECODE=1"]:command.extend(["-e",value])
 command.extend(["--entrypoint","python","formwork-cad-backend","-B","-m","pytest","tests/test_import_harness_contract.py","tests/test_import_harness_service.py","tests/test_staged_import_schema_contract.py"])
 command.extend(str(f.relative_to(p/"backend")) for f in sorted((p/"backend/tests").glob("test_import_stage_*.py")))
 command.extend(str(f.relative_to(p/"backend")) for f in sorted((p/"backend/tests").glob("test_drawing_correspondence*.py")))
 command.extend(str(f.relative_to(p/"backend")) for pattern in ["test_linked_source_snapshot.py","test_correspondence_*.py"] for f in sorted((p/"backend/tests").glob(pattern)))
 command.extend(str(f.relative_to(p/"backend")) for f in sorted((p/"backend/tests").glob("test_geometry_quantity*.py")))
 command.extend(str(f.relative_to(p/"backend")) for f in sorted((p/"backend/tests").glob("test_independent_reading*.py")))
 command.extend(str(f.relative_to(p/"backend")) for pattern in ["test_reading_review*.py", "test_reading_checks.py", "test_drawing*cache*.py", "test_comparison_benchmark*.py"] for f in sorted((p/"backend/tests").glob(pattern)))
 command.extend(str(f.relative_to(p/"backend")) for pattern in ["test_offline_comparison*.py", "test_ai_usage_budget*.py"] for f in sorted((p/"backend/tests").glob(pattern)))
 command.extend(str(f.relative_to(p/"backend")) for pattern in ["test_persistent_ai_budget*.py", "test_persistent_comparison*.py"] for f in sorted((p/"backend/tests").glob(pattern)))
 command.extend(str(f.relative_to(p/"backend")) for pattern in ["test_preflight_dispatch*.py", "test_fake_http*.py"] for f in sorted((p/"backend/tests").glob(pattern)))
 command.extend(str(f.relative_to(p/"backend")) for f in sorted((p/"backend/tests").glob("test_prepared_fake_request*.py")))
 command.extend(str(f.relative_to(p/"backend")) for f in sorted((p/"backend/tests").glob("test_local_trial_contract*.py")))
 command.extend(str(f.relative_to(p/"backend")) for f in sorted((p/"backend/tests").glob("test_disabled_ai_adapter*.py")))
 command.extend(str(f.relative_to(p/"backend")) for f in sorted((p/"backend/tests").glob("test_trial_size*.py")))
 if label.startswith("focused"):
  i=command.index("tests/test_import_harness_contract.py");command=command[:i]+[str(f.relative_to(p/"backend")) for f in sorted((p/"backend/tests").glob("test_trial_size*.py"))]
 command.extend(["-q","-p","no:cacheprovider","--tb=short"])
 r=subprocess.run(command,capture_output=True,text=True,timeout=600);after=hashes()
 (d/f"{label}-test-output.txt").write_text(r.stdout+r.stderr)
 (d/f"{label}-test-result.json").write_text(json.dumps({"command":command,"exit_code":r.returncode,"source_unchanged":before==after,"sha256":after},indent=2))
 print(r.stdout+r.stderr);print("Source unchanged:",before==after)
finally:
 subprocess.run(["docker","stop",test],capture_output=True)
 if made_db:subprocess.run(["docker","stop",db],check=True,capture_output=True)
 if made_net:subprocess.run(["docker","network","rm",net],check=True,capture_output=True)
raise SystemExit(r.returncode or (before!=after))
