"""Verify the new migration and its reverse on a disposable internal-only DB."""
from pathlib import Path
import hashlib
import json
import shutil
import subprocess
import tempfile
import time
import uuid

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
frozen = Path(tempfile.mkdtemp(prefix="formwork-trial-migration-"))
for folder in ("src", "alembic"):
    shutil.copytree(ROOT / "backend" / folder, frozen / folder,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
shutil.copy2(ROOT / "backend/alembic.ini", frozen / "alembic.ini")
relevant = ["src/db/models.py", "src/config.py", "alembic.ini"]
relevant += [str(path.relative_to(frozen)) for path in sorted((frozen / "alembic").rglob("*.py"))]
def hashes(base):
    return {name: hashlib.sha256((base / name).read_bytes()).hexdigest() for name in relevant}
before = hashes(frozen)
name = "fw-local-trial-migration-" + uuid.uuid4().hex[:10]
net, database = name + "-net", name + "-db"
network_created = database_created = False
checks = []
report = {"frozen_path": str(frozen), "sha256": before, "checks": checks}
try:
    subprocess.run(["docker", "network", "create", "--internal", net], check=True, capture_output=True)
    network_created = True
    subprocess.run(["docker", "run", "-d", "--rm", "--pull", "never", "--name", database,
        "--network", net, "-e", "POSTGRES_USER=postgres", "-e", "POSTGRES_PASSWORD=synthetic-only",
        "-e", "POSTGRES_DB=formwork_migration", "postgis/postgis:17-3.5"], check=True, capture_output=True)
    database_created = True
    for _ in range(60):
        if subprocess.run(["docker", "exec", database, "pg_isready", "-U", "postgres"], capture_output=True).returncode == 0:
            break
        time.sleep(1)
    else:
        raise RuntimeError("isolated migration database not ready")
    base = ["docker", "run", "--rm", "--pull", "never", "--network", net, "--read-only", "--tmpfs", "/tmp",
            "--mount", f"type=bind,source={frozen},target=/app,readonly", "--workdir", "/app"]
    for value in (f"DATABASE_URL=postgresql+asyncpg://postgres:synthetic-only@{database}:5432/formwork_migration",
                  "DEBUG=true", "JWT_SECRET_KEY=synthetic-only", "GEMINI_API_KEY=", "ANTHROPIC_API_KEY=",
                  "OPENAI_API_KEY=", "PYTHONDONTWRITEBYTECODE=1"):
        base += ["-e", value]
    base += ["--entrypoint", "python", "formwork-trial-render-test:20261110", "-B"]
    for label, args in (("heads", ["heads"]), ("upgrade", ["upgrade", "head"]),
                        ("current", ["current"]), ("downgrade", ["downgrade", "20261110_preflight_dispatch"]),
                        ("reupgrade", ["upgrade", "head"]), ("finalcurrent", ["current"])):
        process = subprocess.run(base + ["-m", "alembic", *args], capture_output=True, text=True, timeout=240)
        (OUT / f"migration-{label}.txt").write_text(process.stdout + process.stderr)
        checks.append({"step": label, "exit_code": process.returncode})
        print(json.dumps(checks[-1]), flush=True)
        if process.returncode:
            break
    report.update(frozen_unchanged=before == hashes(frozen), source_matches_frozen=before == hashes(ROOT / "backend"))
finally:
    if database_created:
        subprocess.run(["docker", "stop", database], check=True, capture_output=True)
    if network_created:
        subprocess.run(["docker", "network", "rm", net], check=True, capture_output=True)
    (OUT / "migration-result.json").write_text(json.dumps(report, indent=2))
raise SystemExit(len(checks) != 6 or any(item["exit_code"] != 0 for item in checks)
                 or not report.get("frozen_unchanged") or not report.get("source_matches_frozen"))
