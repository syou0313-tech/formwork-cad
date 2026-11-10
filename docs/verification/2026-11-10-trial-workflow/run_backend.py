"""Freeze code and run HTTP/DB tests in a disposable, internal-only Docker network."""
from pathlib import Path
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
label = sys.argv[1] if len(sys.argv) > 1 else "final"
assert label.isalnum()
frozen = Path(tempfile.mkdtemp(prefix="formwork-trial-preview-backend-"))
for directory in ("src", "tests"):
    shutil.copytree(ROOT / "backend" / directory, frozen / directory,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
for name in ("pytest.ini", "pyproject.toml"):
    shutil.copy2(ROOT / "backend" / name, frozen / name)
(frozen / "uploads").mkdir()

def hashes(root):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for directory in ("src", "tests") for p in sorted((root / directory).rglob("*.py"))}

before = hashes(frozen)
name = "fw-trial-preview-" + uuid.uuid4().hex[:10]
net, database, test = name + "-net", name + "-db", name + "-test"
made_net = made_db = False
result = {"frozen_path": str(frozen), "before_sha256": before}
try:
    subprocess.run(["docker", "network", "create", "--internal", net], check=True, capture_output=True)
    made_net = True
    subprocess.run(["docker", "run", "-d", "--rm", "--pull", "never", "--name", database,
                    "--network", net, "-e", "POSTGRES_USER=postgres", "-e", "POSTGRES_PASSWORD=synthetic-only",
                    "-e", "POSTGRES_DB=formwork_test_preview", "postgis/postgis:17-3.5"], check=True, capture_output=True)
    made_db = True
    for _ in range(60):
        if subprocess.run(["docker", "exec", database, "pg_isready", "-U", "postgres"], capture_output=True).returncode == 0:
            break
        time.sleep(1)
    else:
        raise RuntimeError("isolated database not ready")
    command = ["docker", "run", "--rm", "--pull", "never", "--name", test, "--network", net,
               "--read-only", "--tmpfs", "/tmp", "--tmpfs", "/app/uploads", "--mount", f"type=bind,source={frozen},target=/app,readonly",
               "--workdir", "/app"]
    for value in (f"DATABASE_URL=postgresql+asyncpg://postgres:synthetic-only@{database}:5432/formwork_test_preview",
                  "UPLOAD_DIR=/tmp/preview", "DEBUG=true", "JWT_SECRET_KEY=synthetic-only",
                  "GEMINI_API_KEY=", "ANTHROPIC_API_KEY=", "OPENAI_API_KEY=", "PYTHONDONTWRITEBYTECODE=1"):
        command.extend(["-e", value])
    command.extend(["--entrypoint", "python", "formwork-trial-render-test:20261110", "-B", "-m", "pytest"])
    selected = sys.argv[2:]
    if selected:
        assert all(value.startswith("tests/test_") and ".." not in value for value in selected)
        command.extend(selected)
    else:
        command.extend(["tests/test_local_trial_workflow.py", "tests/test_local_trial_preview.py", "tests/test_linked_source_snapshot.py",
                    "tests/test_drawing_read_cache.py", "tests/test_reading_checks.py",
                    "tests/test_write_role_coverage.py",
                    "tests/test_projects.py::TestWriteRouteGuardCoverage"])
        for pattern in ("test_local_trial_workflow_independent.py", "test_local_trial_storage.py", "test_local_trial_policy.py", "test_drawings.py", "test_reading_review*.py", "test_trial_size*.py", "test_disabled_ai_adapter*.py", "test_persistent_ai_budget*.py"):
            command.extend(str(p.relative_to(frozen)) for p in sorted((frozen / "tests").glob(pattern)))
    command.extend(["-q", "-p", "no:cacheprovider", "--tb=short"])
    result["command"] = command
    process = subprocess.run(command, capture_output=True, text=True, timeout=600)
    (OUT / f"{label}-output.txt").write_text(process.stdout + process.stderr)
    result.update(exit_code=process.returncode, frozen_unchanged=before == hashes(frozen),
                  source_matches_frozen=before == hashes(ROOT / "backend"))
    print(process.stdout + process.stderr)
    print(json.dumps({k: v for k, v in result.items() if k not in ("before_sha256", "command")}))
finally:
    subprocess.run(["docker", "stop", test], capture_output=True)
    if made_db:
        subprocess.run(["docker", "stop", database], check=True, capture_output=True)
    if made_net:
        subprocess.run(["docker", "network", "rm", net], check=True, capture_output=True)
    (OUT / f"{label}-result.json").write_text(json.dumps(result, indent=2))
raise SystemExit(result.get("exit_code", 1) or not result.get("frozen_unchanged")
                 or not result.get("source_matches_frozen"))
