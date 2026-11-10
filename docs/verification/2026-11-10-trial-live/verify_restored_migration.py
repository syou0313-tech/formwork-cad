"""Restore this release's backup into an internal-only disposable database."""
import gzip
import hashlib
import json
import subprocess
import time
from pathlib import Path

from fingerprint_db import fingerprint

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
RELEASE = Path("/home/syou/backups/formwork-cad/trial-live-20261110-0645")
NAME = "fw-trial-live-restore-20261110"
NETWORK = NAME + "-net"
DATABASE = "formwork_trial_restore"
backup, = (RELEASE / "backup").glob("formwork_dev_*.sql.gz")
source = ROOT / "backend"
hashes = {str(p.relative_to(source)): hashlib.sha256(p.read_bytes()).hexdigest()
          for p in sorted((source / "alembic").rglob("*.py"))}
result = {"backup_sha256": hashlib.sha256(backup.read_bytes()).hexdigest(), "migration_hashes": hashes,
          "network_internal": True, "real_provider_requests": 0, "steps": []}
made_network = made_db = False


def run(name, args, **kwargs):
    process = subprocess.run(args, capture_output=True, text=True, **kwargs)
    (OUT / ("restore-" + name + ".log")).write_text(process.stdout + process.stderr)
    result["steps"].append({"name": name, "exit_code": process.returncode})
    if process.returncode:
        raise RuntimeError(name + " failed; see restricted operation log")
    return process.stdout


try:
    run("network", ["docker", "network", "create", "--internal", NETWORK])
    made_network = True
    run("database", ["docker", "run", "-d", "--rm", "--pull", "never", "--name", NAME,
        "--network", NETWORK, "-e", "POSTGRES_USER=postgres", "-e", "POSTGRES_PASSWORD=synthetic-only",
        "-e", "POSTGRES_DB=postgres",
        json.loads((OUT / "before.json").read_text())["containers_before"]["db"]["image"]])
    made_db = True
    for _ in range(50):
        if subprocess.run(["docker", "exec", NAME, "pg_isready", "-h", "127.0.0.1", "-U", "postgres"], capture_output=True).returncode == 0:
            break
        time.sleep(0.5)
    else:
        raise RuntimeError("isolated DB not ready")
    # The image seeds tiger/topology into its initial database; restore into a
    # genuinely empty template0 database so pg_dump can create those schemas.
    run("empty-database", ["docker", "exec", NAME, "createdb", "-U", "postgres", "--template=template0", DATABASE])
    with gzip.open(backup, "rt") as stream:
        run("data", ["docker", "exec", "-i", NAME, "psql", "-X", "-q", "-U", "postgres", "-d", DATABASE,
                     "-v", "ON_ERROR_STOP=1"], input=stream.read(), timeout=120)
    before = fingerprint(NAME, DATABASE)
    (OUT / "restored-before-fingerprint.json").write_text(json.dumps(before, indent=2) + "\n")
    run("migration", ["docker", "run", "--rm", "--pull", "never", "--network", NETWORK,
        "--read-only", "--tmpfs", "/tmp", "--mount", f"type=bind,source={source},target=/app,readonly", "-w", "/app",
        "-e", f"DATABASE_URL=postgresql+asyncpg://postgres:synthetic-only@{NAME}:5432/{DATABASE}",
        "-e", "DEBUG=true", "-e", "JWT_SECRET_KEY=synthetic-only", "-e", "ANTHROPIC_API_KEY=",
        "-e", "GEMINI_API_KEY=", "-e", "OPENAI_API_KEY=", "-e", "PYTHONDONTWRITEBYTECODE=1",
        "--entrypoint", "alembic", "formwork-trial-render-test:20261110", "upgrade", "head"], timeout=90)
    after = fingerprint(NAME, DATABASE, list(before))
    result["existing_tables"] = len(before)
    result["existing_rows"] = sum(item["count"] for item in before.values())
    result["existing_tables_unchanged"] = before == after
    result["public_backup_matches_baseline"] = before == json.loads((OUT / "database-before.json").read_text())
    head = run("head", ["docker", "exec", NAME, "psql", "-X", "-q", "-U", "postgres", "-d", DATABASE,
                       "-At", "-v", "ON_ERROR_STOP=1", "-c", "SELECT version_num FROM alembic_version"]).strip()
    result["head"] = head
    result["migration_source_unchanged"] = hashes == {str(p.relative_to(source)): hashlib.sha256(p.read_bytes()).hexdigest()
                                                    for p in sorted((source / "alembic").rglob("*.py"))}
    assert result["existing_tables_unchanged"] and result["public_backup_matches_baseline"]
    assert result["migration_source_unchanged"] and head == "20261110_local_trial_workflow"
finally:
    if made_db:
        run("cleanup-db", ["docker", "stop", NAME], timeout=30)
    if made_network:
        run("cleanup-network", ["docker", "network", "rm", NETWORK], timeout=30)
    (OUT / "restored-migration-result.json").write_text(json.dumps(result, indent=2) + "\n")
print(json.dumps({k: v for k, v in result.items() if k != "migration_hashes"}))
