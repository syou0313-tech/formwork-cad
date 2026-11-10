"""Run independent pure adversarial checks without network, credentials, or DB access."""
from pathlib import Path
import hashlib
import json
import subprocess
import sys
import uuid

root = Path(__file__).resolve().parents[3]
directory = Path(__file__).resolve().parent
label = sys.argv[1] if len(sys.argv) > 1 else "initial"
assert label.isalnum()
paths = ["backend/src/services/import_stage_prompts.py", "backend/src/services/import_stage_adapter.py",
         "backend/src/services/import_harness_service.py", "backend/tests/test_import_stage_adversarial.py"]
def hashes():
    return {name: hashlib.sha256((root/name).read_bytes()).hexdigest() for name in paths}
before = hashes()
command = ["docker", "run", "--rm", "--pull", "never", "--network", "none", "--read-only",
           "--tmpfs", "/tmp", "--name", "fw-stage-adversarial-"+uuid.uuid4().hex[:8],
           "--mount", f"type=bind,source={root}/backend,target=/app,readonly", "--workdir", "/app",
           "-e", "PYTHONPATH=/app", "-e", "PYTHONDONTWRITEBYTECODE=1",
           "-e", "GEMINI_API_KEY=", "-e", "ANTHROPIC_API_KEY=", "-e", "OPENAI_API_KEY=",
           "-e", "DATABASE_URL=postgresql+asyncpg://invalid:invalid@127.0.0.1:1/never_access",
           "--entrypoint", "python", "formwork-cad-backend", "-B", "-c",
           "import shutil,pytest; shutil.copy('/app/tests/test_import_stage_adversarial.py','/tmp/test_import_stage_adversarial.py'); raise SystemExit(pytest.main(['/tmp/test_import_stage_adversarial.py','-q','-p','no:cacheprovider','--confcutdir=/tmp','--tb=short','-k','not database_']))"]
result = subprocess.run(command, capture_output=True, text=True, timeout=120)
after = hashes()
(directory/f"independent-{label}-output.txt").write_text(result.stdout+result.stderr)
(directory/f"independent-{label}-result.json").write_text(json.dumps({
    "command": command, "exit_code": result.returncode, "source_unchanged": before==after,
    "sha256_before": before, "sha256_after": after}, indent=2))
print(result.stdout+result.stderr)
print("Source unchanged:", before==after)
raise SystemExit(result.returncode or (before!=after))

