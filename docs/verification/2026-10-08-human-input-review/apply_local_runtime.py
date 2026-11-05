"""Reflect this tested build into the existing local dev stack, without project writes."""
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
IMAGE = "sha256:2abf6ad322c2f7f81668041e40d41bd837f955f420d030a2d647348fdede4adf"
BUILD = "vkn_TbXA8t-MqW8HqyT8y"
VERSION = "geometry-v8-incomplete-input-exclusion"


def command(args, timeout=90):
    result = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError(f"Command failed with exit {result.returncode}; raw output withheld")
    return result.stdout.strip()


def save(name, value):
    (HERE / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def runtime(name):
    checker = HERE.parent / "2026-10-06-product-refinement/check_dev_runtime.py"
    result = json.loads(command(["python3", str(checker)]))
    # Installed kombu Redis Channel._size sums LLEN for every priority bucket.
    # Do not fetch task bodies, arguments, configuration values or credentials.
    queue_probe = """
import json
from src.celery_app import celery_app
names = set(celery_app.amqp.queues)
active = celery_app.control.inspect(timeout=5).active_queues()
if not active:
    raise RuntimeError('No worker queue response')
for queues in active.values():
    names.update(q['name'] for q in queues)
with celery_app.connection_for_read() as connection:
    channel = connection.channel()
    ready = sum(channel._size(name) for name in names)
print(json.dumps({'ready_count': ready, 'queue_count': len(names)}))
"""
    queued = json.loads(command(["docker", "exec", "formwork-celery-dev", "python", "-c", queue_probe]))
    result["broker"] = queued
    result["worker_idle"] = result["worker_idle"] and queued["ready_count"] == 0
    save(name, result)
    return result


def main():
    assert not (HERE / "runtime-apply-start.json").exists(), "Preserve the first rollback record; inspect before retry"
    for tag in ("formwork-cad-frontend:before-human-input-20261008", "formwork-cad-celery-worker:before-human-input-20261008"):
        probe = subprocess.run(["docker", "image", "inspect", tag, "--format", "{{.Id}}"], capture_output=True)
        assert probe.returncode != 0, "Do not overwrite an existing rollback tag"
    full = json.loads((HERE / "backend-full-result.json").read_text())
    assert full["status"] == "passed" and full["exit_code"] == 0 and full["source_unchanged"]
    spec = importlib.util.spec_from_file_location("tested_source", HERE / "run_backend_full.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    tested = json.loads((HERE / "backend-full-source-after.json").read_text())
    assert module.snapshot() == tested, "Backend source changed after full regression"
    actual_backend = command(["docker", "inspect", "formwork-backend-dev", "--format", "{{.Image}}"])
    assert actual_backend == full["image"], "Backend dependency image differs from tested image"
    old_worker_image = command(["docker", "inspect", "formwork-celery-dev", "--format", "{{.Image}}"])
    assert json.loads((HERE / "fixed-oracle-result.json").read_text())["passed"]
    frontend = json.loads((HERE / "frontend-verification.json").read_text())
    assert frontend["browser"]["passed"]
    for source in frontend["source"]:
        assert hashlib.sha256((ROOT / source["path"]).read_bytes()).hexdigest() == source["sha256"]
    candidate = command(["docker", "image", "inspect", "formwork-cad-frontend:human-input-review-20261008", "--format", "{{.Id}}"])
    assert candidate == IMAGE
    # Restart must not implicitly apply an unreviewed database migration.
    current = command(["docker", "exec", "formwork-backend-dev", "alembic", "current"])
    heads = command(["docker", "exec", "formwork-backend-dev", "alembic", "heads"])
    assert current == heads, "Current schema differs from repository migration head"
    before = runtime("runtime-pre-restart.json")
    assert before["worker_idle"], "Never interrupt queued, active or unresponsive work"
    old_image = command(["docker", "inspect", "formwork-frontend-dev", "--format", "{{.Image}}"])
    command(["docker", "tag", old_image, "formwork-cad-frontend:before-human-input-20261008"])
    command(["docker", "tag", old_worker_image, "formwork-cad-celery-worker:before-human-input-20261008"])
    save("runtime-apply-start.json", {"started_at_utc": datetime.now(timezone.utc).isoformat(),
        "old_frontend_image": old_image, "candidate": IMAGE, "schema_head": current,
        "old_worker_image": old_worker_image, "tested_backend_image": full["image"],
        "rollback_tag": "formwork-cad-frontend:before-human-input-20261008"})
    print("Verified tests, unchanged source, migration head and idle worker; reflecting local build.", flush=True)
    command(["docker", "restart", "formwork-backend-dev"])
    for _ in range(12):
        health = command(["docker", "inspect", "formwork-backend-dev", "--format", "{{.State.Health.Status}}"])
        if health == "healthy":
            break
        time.sleep(2)
    assert health == "healthy"
    assert runtime("runtime-before-worker-restart.json")["worker_idle"], "New work arrived; keep worker running"
    # Backend and worker use the same Dockerfile. Run worker against the exact
    # dependency image used by full regression and the isolated HTTP/Celery test.
    command(["docker", "tag", full["image"], "formwork-cad-celery-worker:latest"])
    command(["docker", "compose", "-f", "docker-compose.dev.yml", "up", "-d", "--no-deps", "--no-build", "celery-worker"])
    command(["docker", "tag", IMAGE, "formwork-cad-frontend:latest"])
    command(["docker", "compose", "-f", "docker-compose.dev.yml", "up", "-d", "--no-deps", "--no-build", "frontend"])
    after = runtime("runtime-after.json")
    assert after["health"] == {"http_status": 200, "status": "healthy", "database": "connected"}
    assert after["workers"]["responding_workers"] > 0
    versions = {name: command(["docker", "exec", name, "python", "-c",
        "from src.db.geometry_hash import GEOMETRY_ALGORITHM_VERSION; print(GEOMETRY_ALGORITHM_VERSION)"])
        for name in ("formwork-backend-dev", "formwork-celery-dev")}
    assert all(v == VERSION for v in versions.values())
    worker_image = command(["docker", "inspect", "formwork-celery-dev", "--format", "{{.Image}}"])
    assert worker_image == full["image"]
    final_schema = command(["docker", "exec", "formwork-backend-dev", "alembic", "current"])
    assert final_schema == current
    image = command(["docker", "inspect", "formwork-frontend-dev", "--format", "{{.Image}}"])
    build = command(["docker", "exec", "formwork-frontend-dev", "cat", "/app/.next/BUILD_ID"])
    assert image == IMAGE and build == BUILD
    assert module.snapshot() == tested
    result = {"completed_at_utc": datetime.now(timezone.utc).isoformat(), "passed": True,
        "frontend_image": image, "frontend_build_id": build, "backend_versions": versions,
        "backend_tested_source_unchanged": True, "previous_frontend_image": old_image,
        "worker_image": worker_image, "previous_worker_image": old_worker_image,
        "schema_head_unchanged": final_schema, "real_project_recalculation": False,
        "real_project_input_changes": False, "production_deployment": False,
        "browser_postcheck": "Pending separate synthetic UI verification",
        "human_acceptance": False}
    save("runtime-apply.json", result)
    print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
