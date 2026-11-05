"""Proposed local restart only. Default is read-only; --apply performs the restart.

No image tag, compose configuration, frontend, database schema or project data is
changed by this script. The image ID is not a rollback of bind-mounted source.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess
import time

from read_dev_runtime import HERE, ROOT, collect, command, revision, save


def verified_source(manifest_path: Path) -> dict[str, str]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or not manifest:
        raise RuntimeError("Tested source manifest must be a nonempty path-to-SHA256 mapping")
    required = {str(path.relative_to(ROOT)) for folder in (
        ROOT / "backend/src", ROOT / "backend/alembic/versions")
        for path in folder.rglob("*.py") if "__pycache__" not in path.parts}
    if not required.issubset(manifest):
        raise RuntimeError("Tested manifest omits current production source or migrations")
    for name, expected in manifest.items():
        relative = Path(name)
        if (relative.is_absolute() or ".." in relative.parts or not name.startswith("backend/")
                or relative.suffix != ".py" or not re.fullmatch(r"[0-9a-f]{64}", str(expected))):
            raise RuntimeError("Unexpected manifest path/hash; only backend Python source is allowed")
        if hashlib.sha256((ROOT / relative).read_bytes()).hexdigest() != expected:
            raise RuntimeError("Source differs from tested manifest; do not restart")
    return {name: manifest[name] for name in sorted(required)}


def container_source_matches(name: str, source: dict[str, str]) -> bool:
    code = '''
import hashlib,json,sys
from pathlib import Path
source=json.load(sys.stdin)
base=Path.cwd()
ok=all((base/Path(k).relative_to('backend')).is_file() and
       hashlib.sha256((base/Path(k).relative_to('backend')).read_bytes()).hexdigest()==v
       for k,v in source.items())
print(json.dumps({'matches':ok,'checked_file_count':len(source)}))
'''
    result = subprocess.run(["docker", "exec", "-i", name, "python", "-c", code],
                            input=json.dumps(source), capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise RuntimeError("Container source check failed; raw output withheld")
    return json.loads(result.stdout.strip().splitlines()[-1])["matches"]


def assert_ready(runtime: dict, image: str) -> None:
    if not runtime["worker_idle"]:
        raise RuntimeError("Worker/broker is active, unresponsive or inconsistent; do not restart")
    if not runtime["schema"]["matches_head"]:
        raise RuntimeError("Migration current/head mismatch; this script cannot migrate")
    if runtime["health"] != {"http_status": 200, "status": "healthy", "database": "connected"}:
        raise RuntimeError("Backend is not healthy")
    for name in ("formwork-backend-dev", "formwork-celery-dev"):
        if runtime["services"][name]["status"] != "running" or runtime["services"][name]["image_id"] != image:
            raise RuntimeError("Runtime dependency image differs from tested image; no retag/recreate allowed")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tested-source-manifest", type=Path, required=True)
    parser.add_argument("--test-result", type=Path, required=True)
    parser.add_argument("--tested-image-id", required=True)
    parser.add_argument("--run-label", required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", args.run_label):
        raise RuntimeError("Invalid evidence label")
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", args.tested_image_id):
        raise RuntimeError("Use an exact tested image ID")
    evidence = json.loads(args.test_result.read_text(encoding="utf-8"))
    passed = evidence.get("status") == "passed" or evidence.get("passed") is True
    if not passed or evidence.get("exit_code", 0) != 0 or evidence.get("source_unchanged") is False:
        raise RuntimeError("Successful final regression evidence is required")
    source = verified_source(args.tested_source_manifest)
    before = collect()
    assert_ready(before, args.tested_image_id)
    for name in ("formwork-backend-dev", "formwork-celery-dev"):
        if not container_source_matches(name, source):
            raise RuntimeError("Container source mount differs from tested source")
    run_dir = HERE / "runs" / args.run_label
    run_dir.mkdir(parents=True, exist_ok=False)
    save(run_dir / "before.json", before)
    save(run_dir / "tested-source.json", source)
    if not args.apply:
        save(run_dir / "result.json", {"read_only": True, "restart_performed": False,
             "preflight_passed": True, "note": "Proposal only; --apply was not supplied"})
        print(json.dumps({"preflight_passed": True, "restart_performed": False}))
        return
    # Recheck after hashing and writing evidence. There is deliberately no task
    # cancellation, queue purge or database migration fallback.
    verified_source(args.tested_source_manifest)
    ready = collect()
    assert_ready(ready, args.tested_image_id)
    save(run_dir / "immediate-pre-restart.json", ready)
    save(run_dir / "restart-start.json", {"started_at_utc": datetime.now(timezone.utc).isoformat(),
         "scope": ["formwork-backend-dev", "formwork-celery-dev"],
         "image_id": args.tested_image_id,
         "rollback_limit": "Image IDs do not restore earlier bind-mounted source."})
    command(["docker", "restart", "formwork-backend-dev"])
    for _ in range(20):
        healthy = command(["docker", "inspect", "formwork-backend-dev", "--format", "{{.State.Health.Status}}"])
        if healthy == "healthy":
            break
        time.sleep(2)
    if healthy != "healthy":
        raise RuntimeError("Backend restart did not become healthy; worker left untouched")
    between = collect()
    save(run_dir / "before-worker-restart.json", between)
    assert_ready(between, args.tested_image_id)
    verified_source(args.tested_source_manifest)
    # SIGTERM gives Celery its normal warm shutdown. The grace interval exceeds
    # the configured 600-second task hard limit if work arrives after the check.
    command(["docker", "restart", "--time", "660", "formwork-celery-dev"], timeout=720)
    after = None
    for _ in range(6):
        time.sleep(2)
        after = collect()
        if after["workers"]["responding_workers"] > 0 and after["workers"]["response_sets_consistent"]:
            break
    save(run_dir / "after.json", after)
    assert_ready(after, args.tested_image_id)
    if before["services"]["formwork-frontend-dev"] != after["services"]["formwork-frontend-dev"]:
        raise RuntimeError("Frontend changed outside this script; inspect before reporting success")
    if before["schema"]["current"] != revision("current"):
        raise RuntimeError("Schema changed outside this script")
    for name in ("formwork-backend-dev", "formwork-celery-dev"):
        if (before["services"][name]["started_at"] == after["services"][name]["started_at"]
                or not container_source_matches(name, source)):
            raise RuntimeError("Restart/source verification failed")
    verified_source(args.tested_source_manifest)
    save(run_dir / "result.json", {"passed": True, "restart_performed": True,
         "completed_at_utc": datetime.now(timezone.utc).isoformat(),
         "backend_worker_image": args.tested_image_id, "source_matches_tested_manifest": True,
         "schema_unchanged": True, "frontend_unchanged": True,
         "real_project_recalculation": False, "real_project_input_changes": False,
         "scope": "Process restart, source, queue and health checks; not a real-project acceptance test."})
    print(json.dumps({"passed": True, "evidence_directory": str(run_dir)}))


if __name__ == "__main__":
    main()
