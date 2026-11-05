"""Run only the explicitly named, synthetic completion databases and directories.

No compose, environment file, development volume, or existing backup is loaded.
The source and target must initially have no business tables. Never drops a DB.
"""
from __future__ import annotations

import gzip
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tarfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
WORK = HERE / "synthetic-restore-work"
NETWORK = "cad-completion-20261006"
DB_CONTAINER = "cad-completion-db-20261006"
SOURCE = "formwork_restore_source_20261006"
TARGET = "formwork_restore_target_20261006"
BACKEND = "formwork-cad-backend:latest"
FRONTEND = "formwork-cad-frontend:verified-refinement-20261006"
FRONT_CONTAINER = "cad-completion-frontend-restore-20261006"


def run(command: list[str], *, data: bytes | None = None, check: bool = True,
        log: str | None = None) -> subprocess.CompletedProcess:
    result = subprocess.run(command, input=data, capture_output=True, timeout=180)
    if log:
        (HERE / log).write_bytes(result.stdout + result.stderr)
    if check and result.returncode:
        raise RuntimeError(f"Command failed (exit {result.returncode}); log={log or 'not recorded'}")
    return result


def sql(database: str, query: str) -> str:
    if database not in (SOURCE, TARGET):
        raise RuntimeError("Database name is outside the synthetic allowlist")
    return run(["docker", "exec", DB_CONTAINER, "psql", "-X", "-U", "postgres", "-d", database,
                "-v", "ON_ERROR_STOP=1", "-t", "-A", "-c", query]).stdout.decode().strip()


def backend(database: str, uploads: Path, entrypoint: str, arguments: list[str], log: str,
            *, check: bool = True) -> subprocess.CompletedProcess:
    if database not in (SOURCE, TARGET) or not uploads.resolve().is_relative_to(WORK):
        raise RuntimeError("Container target is outside the synthetic allowlist")
    command = [
        "docker", "run", "--rm", "--network", NETWORK, "--read-only", "--tmpfs", "/tmp",
        "--user", f"{os.getuid()}:{os.getgid()}",
        "--cap-drop=ALL", "--security-opt", "no-new-privileges", "--entrypoint", entrypoint,
        "-e", f"DATABASE_URL=postgresql+asyncpg://postgres@auditdb:5432/{database}",
        "-e", "ENVIRONMENT=testing", "-e", "DEBUG=false", "-e", "PYTHONDONTWRITEBYTECODE=1",
        "-e", "PYTHONPATH=/app",
        "-e", "JWT_SECRET_KEY=synthetic-restore-fixture-not-a-real-key-20261006",
        "-e", "REDIS_URL=redis://unavailable-synthetic-redis:6379/15",
        "-e", "AI_PROVIDER=gemini", "-e", "GEMINI_API_KEY=synthetic-disabled-no-network",
        "-v", f"{ROOT / 'backend/src'}:/app/src:ro",
        "-v", f"{ROOT / 'backend/alembic'}:/app/alembic:ro",
        "-v", f"{HERE}:/evidence", "-v", f"{uploads}:/app/uploads",
        BACKEND, *arguments,
    ]
    return run(command, check=check, log=log)


def sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def verify_frontend_image() -> dict:
    image_id = run(["docker", "image", "inspect", FRONTEND, "--format", "{{.Id}}"]).stdout.decode().strip()
    prior = run(["docker", "container", "inspect", FRONT_CONTAINER, "--format", "{{.Id}}"], check=False)
    if prior.returncode == 0:
        raise RuntimeError("Isolated frontend container already exists; refusing to replace it")
    run(["docker", "run", "-d", "--name", FRONT_CONTAINER, "--network", "none", "--read-only",
         "--tmpfs", "/tmp", "--cap-drop=ALL", "--security-opt", "no-new-privileges",
         "-e", "HOSTNAME=0.0.0.0", FRONTEND], log="frontend-restore-start.log")
    try:
        build_id = run(["docker", "exec", FRONT_CONTAINER, "cat", "/app/.next/BUILD_ID"]).stdout.decode().strip()
        probe = "fetch('http://127.0.0.1:3000/login').then(async r=>{const t=await r.text();console.log(JSON.stringify({status:r.status,html:t.includes('<html')}));if(r.status!==200||!t.includes('<html'))process.exit(1)}).catch(()=>process.exit(1))"
        for attempt in range(20):
            response = run(["docker", "exec", FRONT_CONTAINER, "node", "-e", probe], check=False)
            if response.returncode == 0:
                break
            time.sleep(0.25)
        else:
            raise RuntimeError("Isolated frontend did not serve its login HTML")
        network = run(["docker", "inspect", FRONT_CONTAINER, "--format", "{{.HostConfig.NetworkMode}}"])
        assert network.stdout.decode().strip() == "none"
        result = {"image": FRONTEND, "image_id": image_id, "build_id": build_id,
                  "network": "none", "http": json.loads(response.stdout),
                  "development_replaced": False, "backend_database_access": False}
        assert build_id == "o74fX0MXYGp9DpFStnS2G"
        (HERE / "frontend-image-restore.json").write_text(json.dumps(result, indent=2) + "\n")
        return result
    finally:
        # Only the exact container created above is removed; no volumes or images.
        run(["docker", "rm", "-f", FRONT_CONTAINER], log="frontend-restore-cleanup.log")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--resume-empty-source", action="store_true",
                        help="Continue after migration only; source projects and target business schema must still be empty")
    parser.add_argument("--resume-seed", action="store_true",
                        help="Continue the named synthetic project only before drawings or members have been added")
    arguments = parser.parse_args()
    started = time.monotonic()
    assert run(["docker", "network", "inspect", NETWORK, "--format", "{{.Internal}}"]
               ).stdout.decode().strip() == "true"
    for database in (SOURCE, TARGET):
        assert sql(database, "SELECT current_database()") == database
        count = sql(database, "SELECT count(*) FROM information_schema.tables WHERE table_schema='public' "
                             "AND table_type='BASE TABLE' AND table_name <> 'spatial_ref_sys'")
        resume_empty = (database == SOURCE and arguments.resume_empty_source
                        and sql(SOURCE, "SELECT count(*) FROM projects") == "0")
        resume_seed = (database == SOURCE and arguments.resume_seed
                       and sql(SOURCE, "SELECT count(*) FROM projects") == "1"
                       and sql(SOURCE, "SELECT name FROM projects") == "SYNTHETIC_RESTORE_20261006"
                       and all(sql(SOURCE, f"SELECT count(*) FROM {table}") == "0"
                               for table in ("drawings", "members", "snapshots")))
        if count != "0" and not (resume_empty or resume_seed):
            raise RuntimeError(f"{database} is not empty; refusing to overwrite it")
    if WORK.exists() and any(path.is_file() for path in WORK.rglob("*")):
        raise RuntimeError("Synthetic work directory already exists; never overwrite evidence")
    source_files, target_files = WORK / "source-uploads", WORK / "target-uploads"
    source_files.mkdir(parents=True, exist_ok=True)
    target_files.mkdir(exist_ok=True)
    backend(SOURCE, source_files, "alembic", ["upgrade", "head"], "restore-schema.log")
    backend(SOURCE, source_files, "python", ["/evidence/restore_fixture.py", "seed", "source"], "restore-seed.log")
    print("Synthetic source seeded, approved, and page images verified", flush=True)

    dump = run(["docker", "exec", DB_CONTAINER, "pg_dump", "-U", "postgres", "--no-owner",
                "--no-acl", SOURCE], log="restore-pg-dump.log").stdout
    assert len(dump) > 1024 and b"PostgreSQL database dump complete" in dump
    assert b"CREATE TABLE public.members" in dump
    compressed = gzip.compress(dump, mtime=0)
    (WORK / "synthetic-database.sql.gz").write_bytes(compressed)
    assert gzip.decompress(compressed) == dump
    archive_path = WORK / "synthetic-uploads.tar.gz"
    with tarfile.open(archive_path, "w:gz") as archive:
        for path in source_files.rglob("*"):
            if path.is_file() and not path.name.endswith((".view.png", ".thumb.png", ".tmp")):
                archive.add(path, arcname=path.relative_to(source_files))
    source = json.loads((HERE / "restore-source.json").read_text())
    with tarfile.open(archive_path, "r:gz") as archive:
        names = sorted(member.name for member in archive.getmembers() if member.isfile())
    assert names == sorted(item["path"] for item in source["files"])
    assert all(not name.endswith((".view.png", ".thumb.png")) for name in names)

    restore_command = ["docker", "exec", "-i", DB_CONTAINER, "psql", "-X", "-U", "postgres",
                       "-d", TARGET, "-v", "ON_ERROR_STOP=1", "--single-transaction"]
    run(restore_command, data=dump, log="restore-database.log")
    missing = backend(TARGET, target_files, "python", ["/evidence/restore_fixture.py", "snapshot", "target"],
                      "restore-missing-files.log", check=False)
    assert missing.returncode != 0 and b"FileNotFoundError" in missing.stderr
    with tarfile.open(archive_path, "r:gz") as archive:
        for member in archive.getmembers():
            assert member.isfile() and (target_files / member.name).resolve().is_relative_to(target_files)
        archive.extractall(target_files, filter="data")
    backend(TARGET, target_files, "python", ["/evidence/restore_fixture.py", "snapshot", "target"], "restore-verify.log")
    restored = json.loads((HERE / "restore-target.json").read_text())
    assert source == restored, "Restored business data, approvals, files, or page images differ"
    duplicate = run(restore_command, data=dump, check=False, log="restore-nonempty-rejected.log")
    assert duplicate.returncode != 0, "Restoring into a populated database must not appear successful"
    backend(TARGET, target_files, "python", ["/evidence/restore_fixture.py", "snapshot", "target"], "restore-after-rejected.log")
    assert source == json.loads((HERE / "restore-target.json").read_text())
    frontend = verify_frontend_image()
    result = {"passed": True, "synthetic_only": True, "network": NETWORK, "internal_network": True,
              "source_database": SOURCE, "target_database": TARGET, "development_database_access": False,
              "tables_equal": list(source["tables"]), "members": 3, "approved_snapshots": 1,
              "calculation_reasons": 3, "original_files": 2, "regenerated_page_images": 3,
              "missing_files_rejected": True, "populated_database_restore_rejected": True,
              "failed_restore_left_target_unchanged": True, "cache_files_excluded": True,
              "database_backup_sha256": sha256(compressed),
              "uploads_backup_sha256": sha256(archive_path.read_bytes()),
              "frontend_image": frontend, "elapsed_seconds": round(time.monotonic() - started, 2)}
    (HERE / "restore-result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
