"""Isolated full-backend verification; never starts or modifies the application services."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import time
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
DB = "formwork_full"
FIXTURE_DB = "formwork_test_full"
CONTAINER = "formwork-noritake-1009-geometry-full"
IMAGE = "formwork-cad-backend"


def now():
    return datetime.now(timezone.utc).isoformat()


def snapshot():
    paths = set()
    for folder in ("backend/src", "backend/tests", "backend/scripts", "backend/alembic"):
        for path in (ROOT / folder).rglob("*"):
            if path.is_file() and not any(p in ("__pycache__", ".pytest_cache", ".git") for p in path.parts) and path.suffix not in (".pyc", ".pyo") and not path.name.startswith(".env"):
                paths.add(path)
    for name in ("backend/pytest.ini", "backend/requirements.txt", "backend/requirements-dev.txt", "backend/pyproject.toml", "backend/Dockerfile"):
        path = ROOT / name
        if path.is_file():
            paths.add(path)
    return {str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(paths)}


def write_json(name, value):
    (HERE / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--network", required=True)
    args = parser.parse_args()
    internal = subprocess.check_output(["docker", "network", "inspect", args.network, "--format", "{{.Internal}}"], text=True).strip()
    if internal != "true":
        raise SystemExit("Refusing non-internal test network")
    if (HERE / "backend-full-source-before.json").exists():
        raise SystemExit("Existing verification evidence must not be overwritten")
    image_id = subprocess.check_output(["docker", "image", "inspect", IMAGE, "--format", "{{.Id}}"], text=True).strip()
    command = ["docker", "run", "--name", CONTAINER, "--network", args.network,
               "--read-only", "--tmpfs", "/tmp:rw,nosuid,nodev,size=512m",
               "--tmpfs", "/app/uploads:rw,nosuid,nodev,size=64m", "--entrypoint", "python",
               "-w", "/tmp", "-e", "PYTHONPATH=/repo/backend:/evidence", "-e", "PYTHONPYCACHEPREFIX=/tmp/pycache",
               "-e", "PYTHONUNBUFFERED=1", "-e", "AI_PROVIDER=gemini", "-e", "GEMINI_API_KEY=",
               "-e", "ANTHROPIC_API_KEY=", "-e", "REDIS_URL=redis://127.0.0.1:1/15",
               "-e", "IMPORT_LOOP_TEST_DATABASE_URL=postgresql+asyncpg://postgres@auditdb:5432/formwork_test_import_loop",
               "-e", f"DATABASE_URL=postgresql+asyncpg://postgres@auditdb:5432/{DB}",
               "-v", f"{ROOT}:/repo:ro", "-v", f"{HERE}:/evidence:rw", image_id,
               "-m", "pytest", "/repo/backend/tests", "-q", "--tb=short", "--durations=20",
               "-p", "no:cacheprovider", "-o", "asyncio_mode=auto", "-p", "full_progress", "--junitxml=/evidence/backend-full.junit.xml"]
    before = snapshot()
    record = {"started_at_utc": now(), "status": "running", "database": DB, "fixture_database": FIXTURE_DB,
              "network": args.network, "network_internal": True, "container": CONTAINER,
              "image": image_id, "source_file_count": len(before), "command": command,
              "actual_project_database_used": False, "external_ai_keys_empty": True,
              "redis_is_intentionally_unreachable": True}
    write_json("backend-full-source-before.json", before)
    write_json("backend-full-result.json", record)
    print(json.dumps(record, ensure_ascii=False), flush=True)
    started = time.monotonic()
    try:
        with (HERE / "backend-full.log").open("w", encoding="utf-8") as log:
            result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=3600)
        record["exit_code"] = result.returncode
        record["status"] = "passed" if result.returncode == 0 else "failed"
    except BaseException as exc:
        record.update(status="runner_error", error_type=type(exc).__name__)
        raise
    finally:
        state = subprocess.run(["docker", "inspect", CONTAINER, "--format", "{{json .State}}"], capture_output=True, text=True)
        record["container_state_before_cleanup"] = json.loads(state.stdout) if state.returncode == 0 else None
        cleanup = subprocess.run(["docker", "rm", "-f", CONTAINER], capture_output=True, text=True)
        record["own_container_removed"] = cleanup.returncode == 0
        after = snapshot()
        write_json("backend-full-source-after.json", after)
        record.update(finished_at_utc=now(), elapsed_seconds=round(time.monotonic() - started, 3),
                      source_unchanged=before == after,
                      changed_source_paths=sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k)))
        junit = HERE / "backend-full.junit.xml"
        if junit.exists():
            root = ET.parse(junit).getroot()
            suites = [root] if root.tag == "testsuite" else list(root.findall("testsuite"))
            record["junit_counts"] = {key: sum(int(s.get(key, 0)) for s in suites) for key in ("tests", "failures", "errors", "skipped")}
            record["failed_tests"] = [{"class": t.get("classname"), "name": t.get("name"),
                "type": child.tag, "message": child.get("message")} for t in root.iter("testcase")
                for child in t if child.tag in ("failure", "error")]
        write_json("backend-full-result.json", record)
        print(json.dumps(record, ensure_ascii=False, indent=2), flush=True)
    raise SystemExit(record["exit_code"] or (0 if record["source_unchanged"] else 2))


if __name__ == "__main__":
    main()
