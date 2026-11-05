"""Apply the verified local build after an idle-worker check; no project writes."""
import importlib.util
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from datetime import datetime, timezone

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
EXPECTED_IMAGE = "sha256:73fbc33a78ef792f4d248341369d02f7efb5fa5492bbbdf8c84e77806089afc3"
EXPECTED_BUILD = "sqViT1p-ktJv91Tzdy8Zc"
EXPECTED_VERSION = "geometry-v7-stable-faces-reviewed-input"
NODE = "/home/syou/.nvm/versions/node/v22.22.2/bin/node"


def command(args, timeout=120):
    return subprocess.run(args, cwd=ROOT, check=True, capture_output=True,
                          text=True, timeout=timeout).stdout.strip()


def logged(args, filename, timeout=120, env=None):
    with (HERE / filename).open("w") as log:
        subprocess.run(args, cwd=ROOT, check=True, stdout=log,
                       stderr=subprocess.STDOUT, timeout=timeout, env=env)


def runtime(filename):
    checker = HERE.parent / "2026-10-06-product-refinement/check_dev_runtime.py"
    result = json.loads(command([sys.executable, str(checker)], timeout=90))
    (HERE / filename).write_text(json.dumps(result, indent=2))
    return result


def main():
    full = json.loads((HERE / "backend-full-run.json").read_text())
    assert full["shell_exit_code"] == 0 and full["source_unchanged"], "Full suite not successful"
    spec = importlib.util.spec_from_file_location("tested_source", HERE / "run_backend_verification.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    tested = json.loads((HERE / "backend-full-source-after.json").read_text())
    assert module.snapshot() == tested, "Backend source changed after full suite"
    frontend = json.loads((HERE / "frontend-verification.json").read_text())
    assert frontend["source_unchanged"] and len(frontend["checks"]) == 3
    assert not any(frontend["checks"].values()), "Frontend checks not successful"
    current_frontend = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                        for p in sorted((ROOT / "frontend/src").rglob("*")) if p.is_file()}
    assert current_frontend == json.loads((HERE / "frontend-source.json").read_text())
    candidate = json.loads((HERE / "candidate-verified/opening-browser-result.json").read_text())
    assert candidate["passed"], "Candidate browser checks not successful"
    image = command(["docker", "image", "inspect", "formwork-cad-frontend:latest", "--format", "{{.Id}}"])
    assert image == EXPECTED_IMAGE, "Frontend candidate differs from the built image"
    old = command(["docker", "inspect", "formwork-frontend-dev", "--format", "{{.Image}}"])
    before = runtime("runtime-pre-restart.json")
    assert before["worker_idle"], "Do not interrupt an active or unresponsive worker"
    print("Verified source and idle worker. Restarting local backend and worker.", flush=True)
    compose = ["docker", "compose", "-f", "docker-compose.dev.yml"]
    logged(compose + ["restart", "backend", "celery-worker"], "backend-worker-restart.log")
    logged(compose + ["up", "-d", "--no-deps", "frontend"], "frontend-deploy.log")
    for attempt in range(3):
        try:
            after = runtime("runtime-after.json")
            assert after["health"]["http_status"] == 200
            assert after["health"]["status"] == "healthy"
            assert after["health"]["database"] == "connected"
            assert after["workers"]["responding_workers"] > 0
            break
        except (AssertionError, subprocess.SubprocessError):
            if attempt == 2:
                raise
            time.sleep(5)
    versions = {}
    for name in ("formwork-backend-dev", "formwork-celery-dev"):
        versions[name] = command(["docker", "exec", name, "python", "-c",
            "from src.db.geometry_hash import GEOMETRY_ALGORITHM_VERSION; print(GEOMETRY_ALGORITHM_VERSION)"])
        assert versions[name] == EXPECTED_VERSION
    deployed = command(["docker", "inspect", "formwork-frontend-dev", "--format", "{{.Image}}"])
    build = command(["docker", "exec", "formwork-frontend-dev", "cat", "/app/.next/BUILD_ID"])
    assert deployed == EXPECTED_IMAGE and build == EXPECTED_BUILD
    print("Local services healthy. Checking the served UI with synthetic API responses.", flush=True)
    env = dict(os.environ, BASE_URL="http://127.0.0.1:3800", RUN_LABEL="deployed", SERVED_BUILD_ID=build)
    logged([NODE, str(HERE / "opening-browser.cjs")], "frontend-deployed-browser.log", timeout=180, env=env)
    command(["docker", "tag", EXPECTED_IMAGE, "formwork-cad-frontend:verified-precision-20261006"])
    result = {"completed_at_utc": datetime.now(timezone.utc).isoformat(),
              "previous_frontend_image": old, "frontend_image": deployed,
              "frontend_build_id": build, "backend_versions": versions,
              "backend_tested_source_unchanged": module.snapshot() == tested,
              "real_project_recalculation": False, "human_acceptance": False,
              "real_login": False, "passed": True}
    assert result["backend_tested_source_unchanged"]
    (HERE / "runtime-deploy.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
