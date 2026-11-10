"""Disposable real HTTP -> Redis -> Celery acceptance; provider transport is synthetic.

start prints only a temporary state-file path. That private file points to a
synthetic session cookie; never copy it into repository evidence. stop removes
only the four specifically named containers and network created by this script.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from urllib import request, error
from uuid import uuid4

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
IMAGE = "formwork-trial-render-test:20261110"


def call(command, **kwargs):
    result = subprocess.run(command, capture_output=True, text=True, timeout=120, **kwargs)
    if result.returncode:
        (OUT / "acceptance-setup-error.txt").write_text(result.stdout + result.stderr)
        raise RuntimeError(f"Synthetic command failed ({result.returncode}): " + result.stderr[-2000:])
    return result.stdout


def source_hashes(folder):
    paths = list((folder / "src").rglob("*.py")) + list((folder / "alembic").rglob("*.py"))
    paths += [folder / "requirements.txt", folder / "alembic.ini"]
    return {str(path.relative_to(folder)): hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(paths)}


def start():
    work = Path(tempfile.mkdtemp(prefix="formwork-trial-acceptance-"))
    work.chmod(0o700)
    frozen, proof, uploads = [work / name for name in ("backend", "proof", "uploads")]
    for folder in (frozen, proof, uploads):
        folder.mkdir()
    for name in ("src", "alembic"):
        shutil.copytree(ROOT / "backend" / name, frozen / name,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for name in ("alembic.ini", "requirements.txt"):
        shutil.copy2(ROOT / "backend" / name, frozen / name)
    (frozen / "uploads").mkdir()
    shutil.copy2(OUT / "acceptance_support.py", frozen / "acceptance_support.py")
    prefix = "fw-trial-acceptance-" + uuid4().hex[:10]
    names = {name: prefix + "-" + name for name in ("db", "redis", "api", "worker")}
    state_path = work / "state-private.json"
    state = dict(workspace=str(work), frozen_path=str(frozen), fixture_path=str(proof / "fixture-private.json"),
                 network=prefix + "-net", containers=names, source_hashes=source_hashes(frozen))
    state_path.write_text(json.dumps(state))
    state_path.chmod(0o600)
    org = str(uuid4())
    env = [f"DATABASE_URL=postgresql+asyncpg://postgres:synthetic-only@{names['db']}:5432/formwork_trial",
           f"REDIS_URL=redis://{names['redis']}:6379/0", "DEBUG=true", "LOG_LEVEL=WARNING",
           "JWT_SECRET_KEY=synthetic-acceptance-only", "ACCESS_TOKEN_EXPIRE_MINUTES=180",
           "ANTHROPIC_API_KEY=synthetic-transport-only", "GEMINI_API_KEY=", "OPENAI_API_KEY=",
           "LOCAL_TRIAL_LIVE_ENABLED=true", f"LOCAL_TRIAL_ENV_ORGANIZATION_ID={org}",
           "PYTHONDONTWRITEBYTECODE=1"]
    common = ["docker", "run", "--rm", "--pull", "never", "--network", state["network"],
              "--user", f"{os.getuid()}:{os.getgid()}", "--read-only", "--tmpfs", "/tmp",
              "--mount", f"type=bind,source={frozen},target=/app,readonly",
              "--mount", f"type=bind,source={proof},target=/proof",
              "--mount", f"type=bind,source={uploads},target=/app/uploads", "-w", "/app"]
    for item in env:
        common.extend(["-e", item])
    try:
        call(["docker", "network", "create", "--internal", state["network"]])
        call(["docker", "run", "-d", "--rm", "--pull", "never", "--name", names["db"],
              "--network", state["network"], "-e", "POSTGRES_USER=postgres", "-e", "POSTGRES_PASSWORD=synthetic-only",
              "-e", "POSTGRES_DB=formwork_trial", "postgis/postgis:17-3.5"])
        call(["docker", "run", "-d", "--rm", "--pull", "never", "--name", names["redis"],
              "--network", state["network"], "redis:7-alpine", "redis-server", "--save", "", "--appendonly", "no"])
        for _ in range(40):
            if subprocess.run(["docker", "exec", names["db"], "pg_isready", "-h", "127.0.0.1", "-U", "postgres"], capture_output=True).returncode == 0:
                break
            time.sleep(0.5)
        else:
            raise RuntimeError("isolated database not ready")
        call(common + ["--entrypoint", "python", IMAGE, "-B", "-m", "src.scripts.bootstrap_empty_db"])
        migrations = call(common + ["--entrypoint", "alembic", IMAGE, "upgrade", "head"])
        (proof / "migration-output.txt").write_text(migrations)
        call(common + ["--entrypoint", "python", IMAGE, "-B", "acceptance_support.py", "seed"])
        persistent = common.copy()
        persistent.remove("--rm")
        call(persistent + ["-d", "--name", names["worker"], "--entrypoint", "python", IMAGE,
                       "-B", "acceptance_support.py", "worker"])
        call(persistent + ["-d", "--name", names["api"], "--entrypoint", "uvicorn",
                       IMAGE, "src.main:app", "--host", "0.0.0.0", "--port", "8000", "--log-level", "warning"])
        details = json.loads(call(["docker", "inspect", names["api"]]))[0]
        address = details["NetworkSettings"]["Networks"][state["network"]]["IPAddress"]
        state["api_url"] = "http://" + address + ":8000"
        state["internal_network"] = json.loads(call(["docker", "network", "inspect", state["network"]]))[0]["Internal"]
        assert state["internal_network"] is True
        state_path.write_text(json.dumps(state))
        for _ in range(60):
            try:
                with request.urlopen(state["api_url"] + "/api/health", timeout=1) as response:
                    if response.status == 200:
                        break
            except (OSError, error.URLError):
                pass
            time.sleep(0.5)
        else:
            raise RuntimeError("isolated API not ready")
        print(str(state_path))
    except BaseException:
        for service in ("api", "worker"):
            result = subprocess.run(["docker", "logs", names[service]], capture_output=True, text=True)
            (OUT / f"acceptance-{service}-setup.log").write_text(result.stdout + result.stderr)
        stop(state_path)
        raise


def exercise(state_path, region_count=1):
    assert region_count in {1, 2, 4}
    state = json.loads(Path(state_path).read_text())
    fixture = json.loads(Path(state["fixture_path"]).read_text())
    proof = Path(state["workspace"]) / "proof"
    cookie = "; ".join(key + "=" + value for key, value in fixture["cookies"].items())
    requests_path = proof / "requests.jsonl"
    previous_calls = len(requests_path.read_text().splitlines()) if requests_path.exists() else 0
    records = []
    def http(method, path, body=None, expected=200):
        data = None if body is None else json.dumps(body).encode()
        req = request.Request(state["api_url"] + path, data=data, method=method,
                              headers={"Cookie": cookie, "Content-Type": "application/json"})
        with request.urlopen(req, timeout=70) as response:
            content = response.read()
            assert response.status == expected
            records.append(dict(method=method, path=path, status=response.status))
            return content if response.headers.get("Content-Type", "").startswith("image/") else json.loads(content)
    regions = [[0.1, 0.2, 0.5, 0.6]] if region_count == 1 else [
        [0, 0, 0.5, 0.5], [0.5, 0, 1, 0.5], [0, 0.5, 0.5, 1], [0.5, 0.5, 1, 1]][:region_count]
    selection = dict(mode={1: "small", 2: "medium", 4: "large"}[region_count],
                     drawing_id=fixture["drawing_id"], source_sha256=fixture["source_sha256"],
                     page=1, regions=regions, selection_id=str(uuid4()))
    base = f"/api/floors/{fixture['floor_id']}/local-trial-preparations"
    preview = http("POST", f"/api/floors/{fixture['floor_id']}/local-trial-preview", selection)
    prepared = http("POST", base, {**selection, "preview_digest": preview["preview_digest"]})
    for item in prepared["images"]:
        png = http("GET", item["image_url"])
        assert hashlib.sha256(png).hexdigest() == item["sha256"]
        assert (item["width"], item["height"]) == ((320, 240) if region_count == 1 else (400, 300))
    route = base + "/" + prepared["id"]
    version = dict(generation=prepared["generation"], contract_digest=prepared["contract_digest"])
    approved = http("POST", route + "/approval", {**version, "consent": True,
                    "api_subtotal_limit_usd": prepared["api_subtotal_upper_bound_usd"]})
    assert approved["status"] == "approved"
    assert http("POST", route + "/execute", version, expected=202)["status"] == "running"
    for _ in range(80):
        result = http("GET", route)
        if result["status"] != "running":
            break
        time.sleep(0.25)
    assert result["status"] == "review_ready", result["status"]
    assert result["result"]["quantity_adoption"] is False
    calls = [json.loads(line) for line in requests_path.read_text().splitlines()[previous_calls:]]
    expected_calls = region_count * 3
    assert len(calls) == expected_calls
    assert [item["image_sha256"] for item in calls] == [item["sha256"] for item in prepared["images"] for _ in range(3)]
    inspected = json.loads(call(["docker", "exec", state["containers"]["worker"], "python", "-B",
                                 "acceptance_support.py", "inspect", prepared["id"]]))
    assert [item["payload_sha256"] for item in calls] == inspected["payload_digests"]
    call(["docker", "exec", state["containers"]["worker"], "python", "-B", "acceptance_support.py", "replay", prepared["id"]])
    time.sleep(1)
    assert len(requests_path.read_text().splitlines()) == previous_calls + expected_calls
    report = dict(status="passed", api_http=records, transport_calls=calls, database=inspected,
                  duplicate_delivery_additional_calls=0, internal_network=state["internal_network"],
                  real_provider_requests=0, customer_files_used=False, source_hashes=state["source_hashes"],
                  frozen_unchanged=state["source_hashes"] == source_hashes(Path(state["frozen_path"])),
                  source_matches_frozen=state["source_hashes"] == source_hashes(ROOT / "backend"))
    report["region_count"] = region_count
    filename = "http-celery-result.json" if region_count == 1 else f"http-celery-{region_count}-regions-result.json"
    (OUT / filename).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({key: value for key, value in report.items() if key not in {"source_hashes", "api_http", "transport_calls"}}, ensure_ascii=False))


def stop(state_path):
    state = json.loads(Path(state_path).read_text())
    assert state["network"].startswith("fw-trial-acceptance-")
    for name in ("api", "worker", "redis", "db"):
        target = state["containers"][name]
        assert target.startswith("fw-trial-acceptance-")
        subprocess.run(["docker", "stop", target], capture_output=True, timeout=30)
        subprocess.run(["docker", "rm", target], capture_output=True, timeout=30)
    subprocess.run(["docker", "network", "rm", state["network"]], capture_output=True, timeout=30)
    print("Disposable acceptance containers stopped.")


if __name__ == "__main__":
    if sys.argv[1] == "start":
        start()
    elif sys.argv[1] == "exercise":
        exercise(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 1)
    elif sys.argv[1] == "stop":
        stop(sys.argv[2])
    else:
        raise SystemExit("Use start, exercise <private-state-file>, or stop <private-state-file>")
