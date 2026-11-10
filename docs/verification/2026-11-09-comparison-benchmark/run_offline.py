"""Use installed image, no network/DB, repository read-only, no provider keys."""
from pathlib import Path
import hashlib
import json
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
command = ["docker", "run", "--rm", "--pull", "never", "--network", "none", "--read-only",
           "--tmpfs", "/tmp", "--mount", f"type=bind,source={ROOT},target=/workspace,readonly",
           "--workdir", "/workspace/docs/verification/2026-11-09-comparison-benchmark"]
for env in ["GEMINI_API_KEY=", "ANTHROPIC_API_KEY=", "OPENAI_API_KEY=", "DEBUG=true",
            "JWT_SECRET_KEY=synthetic-only", "UPLOAD_DIR=/tmp/synthetic", "PYTHONDONTWRITEBYTECODE=1",
            "DATABASE_URL=postgresql+asyncpg://unused:unused@127.0.0.1:1/unused"]:
    command += ["-e", env]
command += ["--entrypoint", "python", "formwork-cad-backend", "-B"]
files = [*ROOT.glob("backend/src/**/*.py"), HERE/"benchmark.py", HERE/"test_metrics.py",
         ROOT/"backend/tests/test_geometry_quantity_adversarial.py"]
def hashes():
    return {str(f.relative_to(ROOT)): hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(files)}
before = hashes()
tests = subprocess.run(command+["-m", "unittest", "-v", "test_metrics"], capture_output=True, text=True, timeout=60)
(HERE/"metric-tests.txt").write_text(tests.stdout+tests.stderr)
result = subprocess.run(command+["benchmark.py"], capture_output=True, text=True, timeout=60)
(HERE/"synthetic-results.json" if result.returncode == 0 else HERE/"probe-error.txt").write_text(result.stdout if result.returncode == 0 else result.stdout+result.stderr)
after = hashes()
acceptance_passed = False
if result.returncode == 0:
    scores = json.loads(result.stdout)["scores"]
    acceptance_passed = (scores["calculation_exact_member"] == {"tp":5,"fp":0,"fn":0,"precision":1.,"recall":1.}
        and scores["withholding"] == {"tp":7,"fp":0,"fn":0,"precision":1.,"recall":1.}
        and scores["dangerous_decision_count"] == 0
        and scores["reading_exact_tuple"]["precision"] is None
        and scores["reading_exact_tuple"]["recall"] is None)
(HERE/"run-evidence.json").write_text(json.dumps({"command":command, "test_exit_code":tests.returncode,
    "probe_exit_code":result.returncode, "synthetic_acceptance_passed":acceptance_passed, "source_unchanged":before==after, "sha256":before}, indent=2))
print(tests.stdout+tests.stderr)
if result.returncode: print(result.stdout+result.stderr)
else: print(json.dumps(json.loads(result.stdout)["scores"], indent=2))
sys.exit(tests.returncode or result.returncode or (before != after) or not acceptance_passed)
