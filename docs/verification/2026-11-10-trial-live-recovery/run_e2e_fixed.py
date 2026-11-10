"""Recovery E2E: real HTTP -> Redis -> Celery prefork worker -> DB on the worker-fixed image.

Disposable and isolated. Never touches the public dev stack. Derived from
../2026-11-10-trial-workflow/run_acceptance.py (left untouched); differences:
- image: formwork-cad-backend:trial-live-fixed-20261110 (kombu pinned to 5.6.2)
- source: frozen copy of the fixed backup source, mounted read-only
- containers go through /app/entrypoint.sh (bootstrap + alembic upgrade head), as compose does
- worker uses the compose command (prefork, concurrency 2) instead of --pool=solo
- DB / Redis use the image IDs of the public containers
- phase A: AI keys empty, LOCAL_TRIAL_LIVE_ENABLED=false (geometry recalculation via HTTP)
- phase B: synthetic provider transport for local_trial.execute on prefork; environment AI
  keys stay empty, the key is a synthetic organization setting in the disposable DB.
No real provider request is possible: the network is --internal and the transport is replaced.
"""
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
from urllib import request, error
from uuid import uuid4

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
FIXED = Path("/home/syou/backups/formwork-cad/trial-live-20261110-0645/source/backend")
SCRATCH = Path("/tmp/claude-1000/-home-syou/1c1a541b-6762-413b-b035-2c822ee7e6a4/scratchpad")
IMAGE = "formwork-cad-backend:trial-live-fixed-20261110"
PUBLIC = ["formwork-db-dev", "formwork-redis-dev", "formwork-backend-dev", "formwork-frontend-dev", "formwork-ngrok-dev"]
PREFIX = "fwrecov-e2e-" + uuid4().hex[:8]
NAMES = {key: f"{PREFIX}-{key}" for key in ("db", "redis", "api-a", "worker-a", "api-b", "worker-b")}
NETWORK = PREFIX + "-net"
BAD_LOG = re.compile(r"Traceback|WorkerLostError|exited with|exitcode|signal \d+|SIGKILL|SIGSEGV|VersionMismatch|"
                     r"CRITICAL|Unrecoverable|TimeLimitExceeded|ERROR/")


def sh(args, check=True, timeout=180):
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if check and result.returncode:
        raise RuntimeError(f"command failed ({result.returncode}): {' '.join(args[:6])} ... {result.stderr[-1500:]}")
    return result.stdout.strip()


def source_hashes(folder):
    paths = [p for name in ("src", "alembic", "scripts") for p in (folder / name).rglob("*")
             if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"]
    paths += [folder / name for name in ("alembic.ini", "requirements.txt", "entrypoint.sh", "pyproject.toml")]
    return {str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(paths)}


def started_at():
    return {name: sh(["docker", "inspect", "-f", "{{.State.StartedAt}} {{.Image}}", name]) for name in PUBLIC}


def save_logs(key, report):
    name = NAMES[key]
    result = subprocess.run(["docker", "logs", name], capture_output=True, text=True)
    text = result.stdout + result.stderr
    (OUT / f"e2e-{key}.log").write_text(text)
    state = json.loads(sh(["docker", "inspect", name]))[0]
    report["containers"][key] = dict(
        image=state["Image"], restart_count=state["RestartCount"], running=state["State"]["Running"],
        oom_killed=state["State"]["OOMKilled"], exit_code=state["State"]["ExitCode"],
        log_lines=len(text.splitlines()),
        suspicious_log_lines=[line[:300] for line in text.splitlines() if BAD_LOG.search(line)][:40])
    return text


def main():
    report = dict(started_at_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(), prefix=PREFIX,
                  image_tag=IMAGE, containers={}, phases={}, real_provider_requests=0,
                  customer_files_used=False, public_stack_touched=False)
    report["image_id"] = sh(["docker", "image", "inspect", IMAGE, "--format", "{{.Id}}"])
    db_image = sh(["docker", "inspect", "-f", "{{.Image}}", "formwork-db-dev"])
    redis_image = sh(["docker", "inspect", "-f", "{{.Image}}", "formwork-redis-dev"])
    report["db_image_id"], report["redis_image_id"] = db_image, redis_image
    report["public_before"] = started_at()
    original = source_hashes(FIXED)
    report["source_file_count"] = len(original)
    report["fixed_matches_worktree_before"] = original == source_hashes(ROOT / "backend")

    work = SCRATCH / PREFIX
    frozen, proof, uploads = work / "backend", work / "proof", work / "uploads"
    work.mkdir(parents=True)
    work.chmod(0o700)
    for folder in (frozen, proof, uploads):
        folder.mkdir()
    for name in ("src", "alembic", "scripts"):
        shutil.copytree(FIXED / name, frozen / name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for name in ("alembic.ini", "requirements.txt", "entrypoint.sh", "pyproject.toml"):
        shutil.copy2(FIXED / name, frozen / name)
    (frozen / "uploads").mkdir()
    shutil.copy2(OUT / "e2e_support.py", frozen / "e2e_support.py")
    report["frozen_matches_fixed"] = original == source_hashes(frozen)

    def env(live):
        return [f"DATABASE_URL=postgresql://postgres:synthetic-only@{NAMES['db']}:5432/formwork_e2e",
                f"REDIS_URL=redis://{NAMES['redis']}:6379/0", "DEBUG=true", "CORS_ORIGINS=http://localhost:3800",
                "JWT_SECRET_KEY=synthetic-recovery-e2e-only-not-a-secret", "ACCESS_TOKEN_EXPIRE_MINUTES=180",
                "AI_PROVIDER=anthropic", "ANTHROPIC_API_KEY=", "GEMINI_API_KEY=", "OPENAI_API_KEY=", "SENTRY_DSN=",
                f"LOCAL_TRIAL_LIVE_ENABLED={'true' if live else 'false'}", "LOCAL_TRIAL_ENV_ORGANIZATION_ID=",
                "PYTHONDONTWRITEBYTECODE=1", "HOME=/tmp"]

    def base(live):
        args = ["docker", "run", "--pull", "never", "--network", NETWORK,
                "--user", f"{os.getuid()}:{os.getgid()}", "--read-only", "--tmpfs", "/tmp",
                "--mount", f"type=bind,source={frozen},target=/app,readonly",
                "--mount", f"type=bind,source={proof},target=/proof",
                "--mount", f"type=bind,source={uploads},target=/app/uploads", "-w", "/app"]
        for item in env(live):
            args += ["-e", item]
        return args

    def wait_health(key):
        details = json.loads(sh(["docker", "inspect", NAMES[key]]))[0]
        url = "http://" + details["NetworkSettings"]["Networks"][NETWORK]["IPAddress"] + ":8000"
        for _ in range(180):
            try:
                with request.urlopen(url + "/api/health", timeout=2) as response:
                    if response.status == 200:
                        return url, json.loads(response.read())
            except (OSError, error.URLError):
                pass
            if sh(["docker", "inspect", "-f", "{{.State.Running}}", NAMES[key]]) != "true":
                raise RuntimeError(f"{key} exited during startup")
            time.sleep(1)
        raise RuntimeError(f"{key} not healthy")

    def wait_worker(key):
        for _ in range(120):
            logs = subprocess.run(["docker", "logs", NAMES[key]], capture_output=True, text=True)
            if " ready." in logs.stdout + logs.stderr:
                return
            if sh(["docker", "inspect", "-f", "{{.State.Running}}", NAMES[key]]) != "true":
                raise RuntimeError(f"{key} exited during startup")
            time.sleep(1)
        raise RuntimeError(f"{key} not ready")

    def psql(sql):
        return sh(["docker", "exec", NAMES["db"], "psql", "-U", "postgres", "-d", "formwork_e2e", "-At", "-F", "|", "-c", sql])

    try:
        sh(["docker", "network", "create", "--internal", NETWORK])
        report["network_internal"] = sh(["docker", "network", "inspect", NETWORK, "--format", "{{.Internal}}"]) == "true"
        assert report["network_internal"]
        sh(["docker", "run", "-d", "--pull", "never", "--name", NAMES["db"], "--network", NETWORK,
            "-e", "POSTGRES_USER=postgres", "-e", "POSTGRES_PASSWORD=synthetic-only", "-e", "POSTGRES_DB=formwork_e2e",
            db_image])
        sh(["docker", "run", "-d", "--pull", "never", "--name", NAMES["redis"], "--network", NETWORK,
            redis_image, "redis-server", "--save", "", "--appendonly", "no"])
        for _ in range(90):
            ok = subprocess.run(["docker", "exec", NAMES["db"], "psql", "-U", "postgres", "-d", "formwork_e2e", "-h",
                                 "127.0.0.1", "-c", "select 1"], capture_output=True)
            if ok.returncode == 0:
                break
            time.sleep(1)
        else:
            raise RuntimeError("disposable DB not ready")
        time.sleep(2)

        # ---------- phase A: compose-equivalent API + prefork worker, AI disabled ----------
        phase = report["phases"]["A"] = dict(live_enabled=False, http=[])
        sh(base(False) + ["-d", "--name", NAMES["api-a"], IMAGE,
                          "uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000"])
        api, phase["health"] = wait_health("api-a")
        phase["alembic_version"] = psql("select version_num from alembic_version")
        sh(base(False) + ["-d", "--name", NAMES["worker-a"], IMAGE,
                          "celery", "-A", "src.celery_app:celery_app", "worker", "--loglevel=info", "--concurrency=2"])
        wait_worker("worker-a")
        sh(base(False) + ["--rm", "--entrypoint", "python", IMAGE, "-B", "e2e_support.py", "seed"])
        fixture = json.loads((proof / "fixture-private.json").read_text())
        cookie = "; ".join(key + "=" + value for key, value in fixture["cookies"].items())
        phase["versions"] = json.loads(sh(["docker", "exec", NAMES["worker-a"], "python", "-B", "e2e_support.py", "versions"]))
        stats = json.loads(sh(["docker", "exec", NAMES["worker-a"], "celery", "-A", "src.celery_app:celery_app",
                               "inspect", "stats", "--json"]))
        node = next(iter(stats.values()))
        phase["pool"] = {key: node["pool"].get(key) for key in ("implementation", "max-concurrency", "processes")}
        registered = json.loads(sh(["docker", "exec", NAMES["worker-a"], "celery", "-A", "src.celery_app:celery_app",
                                    "inspect", "registered", "--json"]))
        phase["registered"] = sorted(next(iter(registered.values())))

        def http(records, method, path, body=None):
            data = None if body is None else json.dumps(body).encode()
            req = request.Request(api + path, data=data, method=method,
                                  headers={"Cookie": cookie, "Content-Type": "application/json"})
            try:
                with request.urlopen(req, timeout=70) as response:
                    content, status, kind = response.read(), response.status, response.headers.get("Content-Type", "")
            except error.HTTPError as exc:
                content, status, kind = exc.read(), exc.code, exc.headers.get("Content-Type", "")
            records.append(dict(method=method, path=path, status=status))
            if kind.startswith("image/"):
                return status, content
            try:
                return status, json.loads(content)
            except ValueError:
                return status, content[:300].decode("utf-8", "replace")

        members = [
            dict(type="COL", name="C1", width=0.6, depth=0.6, height=3.0, pos_x=0, pos_y=0),
            dict(type="COL", name="C2", width=0.6, depth=0.6, height=3.0, pos_x=6, pos_y=0),
            dict(type="COL", name="C3", width=0.6, depth=0.6, height=3.0, pos_x=0, pos_y=6),
            dict(type="COL", name="C4", width=0.6, depth=0.6, height=3.0, pos_x=6, pos_y=6),
            dict(type="GIR", name="G1", width=6.0, depth=0.4, height=0.7, pos_x=3, pos_y=0),
            dict(type="GIR", name="G2", width=6.0, depth=0.4, height=0.7, pos_x=3, pos_y=6),
            dict(type="SLB", name="S1", width=6.0, depth=6.0, height=0.15, pos_x=3, pos_y=3),
            dict(type="WAL", name="W1", width=0.2, depth=6.0, height=3.0, pos_x=0, pos_y=3),
        ]
        phase["member_posts"] = []
        for item in members:
            status, body = http(phase["http"], "POST", f"/api/floors/{fixture['floor_id']}/members", item)
            phase["member_posts"].append(dict(name=item["name"], type=item["type"], status=status,
                                              detail=None if status == 200 else str(body)[:300]))
        phase["members_in_db"] = int(psql("select count(*) from members"))
        assert phase["members_in_db"] >= 1, "no synthetic member could be created through HTTP"

        phase["recalc"] = []
        for round_number in (1, 2):
            status, accepted = http(phase["http"], "POST", f"/api/projects/{fixture['project_id']}/calculation/recalc", {})
            entry = dict(round=round_number, post_status=status, accepted=accepted)
            phase["recalc"].append(entry)
            assert status == 202, accepted
            start = time.monotonic()
            task = None
            while time.monotonic() - start < 300:
                _, task = http([], "GET", f"/api/spatial-calc/tasks/{accepted['task_id']}")
                if str(task.get("status", "")).upper().endswith(("COMPLETED", "FAILED", "CANCELLED")):
                    break
                time.sleep(1)
            entry["seconds"] = round(time.monotonic() - start, 1)
            entry["final_http_status"] = task
            entry["db_row"] = psql("select status, error, result->>'progress', left(result->>'message', 120) "
                                   f"from background_tasks where id = '{accepted['task_id']}'")
            assert str(task.get("status", "")).upper().endswith("COMPLETED"), task
        status, calc = http(phase["http"], "GET", f"/api/projects/{fixture['project_id']}/calculation?mode=standard")
        phase["calculation_get_status"] = status
        phase["calculation_summary"] = {key: value for key, value in calc.items()
                                        if not isinstance(value, (list, dict))} if isinstance(calc, dict) else str(calc)[:300]
        phase["db_counts"] = dict(zip(
            ("background_tasks_completed", "calculation_reasons", "calculation_histories", "snapshots"),
            psql("select (select count(*) from background_tasks where status::text ilike 'completed'),"
                 "(select count(*) from calculation_reasons),"
                 "(select count(*) from calculation_histories),"
                 "(select count(*) from snapshots)").split("|")))
        # Tasks without an HTTP entry: published from the API container through the same broker.
        phase["export_project_excel"] = json.loads(sh(["docker", "exec", NAMES["api-a"], "python", "-B",
            "e2e_support.py", "publish-export", fixture["project_id"]], timeout=150).splitlines()[-1])
        phase["local_trial_noop"] = json.loads(sh(["docker", "exec", NAMES["api-a"], "python", "-B",
            "e2e_support.py", "publish-trial-noop"]).splitlines()[-1])
        time.sleep(3)
        # After the failing task: the same worker must still accept and finish HTTP-triggered work.
        status, accepted = http(phase["http"], "POST", f"/api/projects/{fixture['project_id']}/calculation/recalc", {})
        assert status == 202, accepted
        task = None
        for _ in range(120):
            _, task = http([], "GET", f"/api/spatial-calc/tasks/{accepted['task_id']}")
            if str(task.get("status", "")).upper().endswith(("COMPLETED", "FAILED")):
                break
            time.sleep(1)
        phase["recalc_after_failed_task"] = dict(post_status=status, final_status=task.get("status"),
                                                 result=task.get("result"))
        assert str(task.get("status", "")).upper().endswith("COMPLETED"), task
        ping = sh(["docker", "exec", NAMES["worker-a"], "celery", "-A", "src.celery_app:celery_app", "inspect", "stats", "--json"])
        phase["pool_after"] = next(iter(json.loads(ping).values()))["pool"].get("processes")
        log_a = save_logs("worker-a", report)
        save_logs("api-a", report)
        phase["worker_task_log"] = [line[:260] for line in log_a.splitlines()
                                    if re.search(r"Task .*(received|succeeded|raised|retry)", line)]
        phase["pool_children_seen"] = sorted(set(re.findall(r"ForkPoolWorker-\d+", log_a)))
        phase["local_trial_noop"]["succeeded_in_worker_log"] = bool(re.search(
            r"Task local_trial\.execute\[" + re.escape(phase["local_trial_noop"]["celery_task_id"]) + r"\] succeeded", log_a))
        phase["status"] = "passed"
        (OUT / "e2e-fixed-image-result.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n")
        for key in ("worker-a", "api-a"):
            sh(["docker", "rm", "-f", NAMES[key]], check=False)

        # ---------- phase B: local_trial.execute on prefork, synthetic provider transport ----------
        phase = report["phases"]["B"] = dict(live_enabled=True, env_ai_keys_empty=True,
                                             provider_key="synthetic organization setting in disposable DB", runs=[])
        sh(base(True) + ["--rm", "--entrypoint", "python", IMAGE, "-B", "e2e_support.py", "seed-org-key"])
        sh(base(True) + ["-d", "--name", NAMES["api-b"], IMAGE,
                         "uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000"])
        api, phase["health"] = wait_health("api-b")
        sh(base(True) + ["-d", "--name", NAMES["worker-b"], IMAGE, "python", "-B", "e2e_support.py", "worker-synthetic-prefork"])
        wait_worker("worker-b")
        requests_path = proof / "requests.jsonl"
        for region_count in (1, 4):
            records = []
            previous = len(requests_path.read_text().splitlines()) if requests_path.exists() else 0
            regions = [[0.1, 0.2, 0.5, 0.6]] if region_count == 1 else [
                [0, 0, 0.5, 0.5], [0.5, 0, 1, 0.5], [0, 0.5, 0.5, 1], [0.5, 0.5, 1, 1]]
            selection = dict(mode={1: "small", 4: "large"}[region_count], drawing_id=fixture["drawing_id"],
                             source_sha256=fixture["source_sha256"], page=1, regions=regions, selection_id=str(uuid4()))
            prefix_path = f"/api/floors/{fixture['floor_id']}/local-trial-preparations"
            status, preview = http(records, "POST", f"/api/floors/{fixture['floor_id']}/local-trial-preview", selection)
            assert status == 200, preview
            status, prepared = http(records, "POST", prefix_path, {**selection, "preview_digest": preview["preview_digest"]})
            assert status == 200, prepared
            for item in prepared["images"]:
                status, png = http(records, "GET", item["image_url"])
                assert status == 200 and hashlib.sha256(png).hexdigest() == item["sha256"]
            route = prefix_path + "/" + prepared["id"]
            version = dict(generation=prepared["generation"], contract_digest=prepared["contract_digest"])
            status, approved = http(records, "POST", route + "/approval", {**version, "consent": True,
                                    "api_subtotal_limit_usd": prepared["api_subtotal_upper_bound_usd"]})
            assert status == 200 and approved["status"] == "approved", approved
            status, running = http(records, "POST", route + "/execute", version)
            assert status == 202 and running["status"] == "running", running
            result = None
            for _ in range(240):
                _, result = http([], "GET", route)
                if result["status"] != "running":
                    break
                time.sleep(0.25)
            calls = [json.loads(line) for line in requests_path.read_text().splitlines()[previous:]] if requests_path.exists() else []
            inspected = json.loads(sh(["docker", "exec", NAMES["worker-b"], "python", "-B", "e2e_support.py",
                                       "inspect", prepared["id"]]).splitlines()[-1])
            sh(["docker", "exec", NAMES["worker-b"], "python", "-B", "e2e_support.py", "replay", prepared["id"]])
            time.sleep(2)
            after_replay = len(requests_path.read_text().splitlines()) - previous if requests_path.exists() else 0
            run = dict(region_count=region_count, api_http=records, final_status=result["status"],
                       quantity_adoption=(result.get("result") or {}).get("quantity_adoption"),
                       synthetic_transport_calls=len(calls), expected_calls=region_count * 3,
                       transport_models=[item["model"] for item in calls],
                       transport_pids=sorted({item["pid"] for item in calls}),
                       image_digests_match=[item["image_sha256"] for item in calls]
                                           == [item["sha256"] for item in prepared["images"] for _ in range(3)],
                       payload_digests_match=[item["payload_sha256"] for item in calls] == inspected["payload_digests"],
                       database=inspected, duplicate_delivery_additional_calls=after_replay - len(calls))
            phase["runs"].append(run)
            assert result["status"] == "review_ready", result["status"]
            assert len(calls) == region_count * 3 and run["image_digests_match"] and run["payload_digests_match"]
            assert run["duplicate_delivery_additional_calls"] == 0 and run["quantity_adoption"] is False
        stats = json.loads(sh(["docker", "exec", NAMES["worker-b"], "celery", "-A", "src.celery_app:celery_app",
                               "inspect", "stats", "--json"]))
        node = next(iter(stats.values()))
        phase["pool"] = {key: node["pool"].get(key) for key in ("implementation", "max-concurrency", "processes")}
        phase["transport_pids_are_pool_children"] = all(
            set(run["transport_pids"]) <= set(phase["pool"]["processes"]) for run in phase["runs"])
        time.sleep(2)
        log_b = save_logs("worker-b", report)
        save_logs("api-b", report)
        phase["worker_task_log"] = [line[:260] for line in log_b.splitlines()
                                    if re.search(r"Task .*(received|succeeded|raised|retry)", line)]
        phase["status"] = "passed"
    except BaseException as exc:
        report["error"] = f"{type(exc).__name__}: {str(exc)[:1500]}"
        for key in ("api-a", "worker-a", "api-b", "worker-b"):
            if key not in report["containers"] and subprocess.run(
                    ["docker", "inspect", NAMES[key]], capture_output=True).returncode == 0:
                save_logs(key, report)
    finally:
        for key, name in NAMES.items():
            assert name.startswith("fwrecov-e2e-")
            subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=60)
        assert NETWORK.startswith("fwrecov-e2e-")
        subprocess.run(["docker", "network", "rm", NETWORK], capture_output=True, timeout=60)
        report["frozen_unchanged"] = original == source_hashes(frozen)
        report["fixed_matches_worktree_after"] = original == source_hashes(ROOT / "backend")
        shutil.rmtree(work, ignore_errors=True)
        names = sh(["docker", "ps", "-a", "--format", "{{.Names}}"]).splitlines()
        nets = sh(["docker", "network", "ls", "--format", "{{.Name}}"]).splitlines()
        report["cleanup"] = dict(containers_left=[n for n in names if n.startswith("fwrecov-e2e-")],
                                 networks_left=[n for n in nets if n.startswith("fwrecov-e2e-")],
                                 workspace_removed=not work.exists())
        report["public_after"] = started_at()
        report["public_unchanged"] = report["public_before"] == report["public_after"]
        report["image_tag_still_matches"] = sh(["docker", "image", "inspect", IMAGE, "--format", "{{.Id}}"]) == report["image_id"]
        report["finished_at_utc"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        (OUT / "e2e-fixed-image-result.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n")
    brief = {key: value for key, value in report.items() if key not in ("phases", "containers")}
    brief["phase_status"] = {key: value.get("status", "incomplete") for key, value in report["phases"].items()}
    print(json.dumps(brief, ensure_ascii=False, indent=1))
    return 0 if all(v == "passed" for v in brief["phase_status"].values()) and len(brief["phase_status"]) == 2 \
        and "error" not in report else 1


if __name__ == "__main__":
    sys.exit(main())
