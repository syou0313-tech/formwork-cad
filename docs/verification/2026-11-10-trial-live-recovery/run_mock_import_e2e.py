"""Drawing-import E2E on the worker-fixed image: real HTTP API -> Redis -> Celery prefork worker -> DB.

Disposable and isolated (prefix fwrecov-import-). Never touches the public dev stack.
- images: postgis/postgis:17-3.5, redis:7-alpine (no compose project label),
  formwork-cad-backend:trial-live-fixed-20261110 for API and worker
- source: temporary copy of the fixed backup source, mounted read-only; uploads in a temp dir
- network: docker --internal, no published ports, --pull never
- AI keys in the environment are empty; LOCAL_TRIAL_LIVE_ENABLED=false
- phase A: compose worker command (prefork, concurrency 2). use_mock import via HTTP, and the
  non-mock tasks without any key (how far they go without a provider)
- phase B: same Celery app on prefork/2 with the outbound httpx transport replaced by a synthetic
  in-process responder; the key is a synthetic organization setting in the disposable DB.
No real provider request is possible. No customer drawing is used (reportlab PDF made in a container).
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
DB_IMAGE = "postgis/postgis:17-3.5"
REDIS_IMAGE = "redis:7-alpine"
PUBLIC = ["formwork-db-dev", "formwork-redis-dev", "formwork-backend-dev", "formwork-celery-dev",
          "formwork-frontend-dev", "formwork-ngrok-dev"]
PREFIX = "fwrecov-import-" + uuid4().hex[:8]
KEYS = ("db", "redis", "api", "api-default", "worker-a", "worker-b")
NAMES = {key: f"{PREFIX}-{key}" for key in KEYS}
NETWORK = PREFIX + "-net"
DB_NAME = "formwork_import_e2e"
HARD_BAD = re.compile(r"Traceback|WorkerLostError|exited with|exitcode|signal \d+|SIGKILL|SIGSEGV|VersionMismatch|"
                      r"CRITICAL|Unrecoverable|TimeLimitExceeded")
RESULT = OUT / "mock-import-e2e-result.json"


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


def public_state():
    return {name: sh(["docker", "inspect", "-f", "{{.State.StartedAt}} {{.Image}} {{.RestartCount}}", name])
            for name in PUBLIC}


def remove_own():
    for name in NAMES.values():
        assert name.startswith("fwrecov-import-")
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=60)


def guard_public_project(report):
    """After every container start: the public compose project must list only the six public containers."""
    listed = sorted(sh(["docker", "ps", "-a", "--filter", "label=com.docker.compose.project=formwork-cad",
                        "--format", "{{.Names}}"]).splitlines())
    report["compose_project_guard_checks"] = report.get("compose_project_guard_checks", 0) + 1
    if listed != sorted(PUBLIC):
        remove_own()
        raise RuntimeError(f"compose project membership changed: {listed}")


def main():
    report = dict(started_at_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(), prefix=PREFIX,
                  image_tag=IMAGE, containers={}, phases={}, real_provider_requests=0,
                  customer_files_used=False, public_stack_touched=False)
    report["image_id"] = sh(["docker", "image", "inspect", IMAGE, "--format", "{{.Id}}"])
    report["db_image"] = dict(tag=DB_IMAGE, id=sh(["docker", "image", "inspect", DB_IMAGE, "--format", "{{.Id}}"]))
    report["redis_image"] = dict(tag=REDIS_IMAGE, id=sh(["docker", "image", "inspect", REDIS_IMAGE, "--format", "{{.Id}}"]))
    report["image_compose_labels"] = {
        tag: json.loads(sh(["docker", "image", "inspect", tag, "--format", "{{json .Config.Labels}}"]) or "null")
        for tag in (IMAGE, DB_IMAGE, REDIS_IMAGE)}
    for labels in report["image_compose_labels"].values():
        assert not (labels or {}).get("com.docker.compose.project"), "image carries a compose project label"
    report["public_before"] = public_state()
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
    shutil.copy2(OUT / "mock_import_support.py", frozen / "mock_import_support.py")
    report["frozen_matches_fixed"] = original == source_hashes(frozen)

    def env(allow_mock):
        items = [f"DATABASE_URL=postgresql://postgres:synthetic-only@{NAMES['db']}:5432/{DB_NAME}",
                 f"REDIS_URL=redis://{NAMES['redis']}:6379/0", "DEBUG=true", "CORS_ORIGINS=http://localhost:3800",
                 "JWT_SECRET_KEY=synthetic-import-e2e-only-not-a-secret", "ACCESS_TOKEN_EXPIRE_MINUTES=180",
                 "AI_PROVIDER=anthropic", "ANTHROPIC_API_KEY=", "GEMINI_API_KEY=", "OPENAI_API_KEY=", "SENTRY_DSN=",
                 "LOCAL_TRIAL_LIVE_ENABLED=false", "LOCAL_TRIAL_ENV_ORGANIZATION_ID=",
                 "PYTHONDONTWRITEBYTECODE=1", "HOME=/tmp"]
        if allow_mock:
            items.append("ALLOW_MOCK_AI_IMPORT=true")
        return items

    def base(allow_mock=False):
        args = ["docker", "run", "--pull", "never", "--network", NETWORK,
                "--user", f"{os.getuid()}:{os.getgid()}", "--read-only", "--tmpfs", "/tmp",
                "--mount", f"type=bind,source={frozen},target=/app,readonly",
                "--mount", f"type=bind,source={proof},target=/proof",
                "--mount", f"type=bind,source={uploads},target=/app/uploads", "-w", "/app"]
        for item in env(allow_mock):
            args += ["-e", item]
        return args

    def start(key, args):
        sh(args)
        guard_public_project(report)
        ports = sh(["docker", "inspect", "-f", "{{json .HostConfig.PortBindings}}", NAMES[key]])
        assert ports in ("{}", "null"), f"{key} publishes ports: {ports}"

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

    def logs_of(key):
        result = subprocess.run(["docker", "logs", NAMES[key]], capture_output=True, text=True)
        return result.stdout + result.stderr

    def wait_worker(key):
        for _ in range(150):
            if " ready." in logs_of(key):
                return
            if sh(["docker", "inspect", "-f", "{{.State.Running}}", NAMES[key]]) != "true":
                raise RuntimeError(f"{key} exited during startup")
            time.sleep(1)
        raise RuntimeError(f"{key} not ready")

    def psql(sql):
        return sh(["docker", "exec", NAMES["db"], "psql", "-U", "postgres", "-d", DB_NAME, "-At", "-F", "|", "-c", sql])

    def db_connections():
        rows = psql("select coalesce(state, 'none'), count(*) from pg_stat_activity "
                    f"where datname = '{DB_NAME}' and pid <> pg_backend_pid() group by 1 order by 1")
        return {line.split("|")[0]: int(line.split("|")[1]) for line in rows.splitlines() if line}

    def save_logs(key):
        text = logs_of(key)
        (OUT / f"mock-import-e2e-{key}.log").write_text(text)
        state = json.loads(sh(["docker", "inspect", NAMES[key]]))[0]
        lines = text.splitlines()
        report["containers"][key] = dict(
            image=state["Image"], restart_count=state["RestartCount"], running=state["State"]["Running"],
            oom_killed=state["State"]["OOMKilled"], exit_code=state["State"]["ExitCode"], log_lines=len(lines),
            hard_bad_log_lines=[line[:300] for line in lines if HARD_BAD.search(line)][:40],
            traceback_lines=sum("Traceback (most recent call last)" in line for line in lines),
            connection_close_error_blocks=sum("Exception closing connection" in line for line in lines),
            event_loop_closed_lines=sum(line.strip() == "RuntimeError: Event loop is closed" for line in lines),
            worker_lost_lines=sum("WorkerLostError" in line for line in lines),
            error_level_lines=[line[:300] for line in lines if "ERROR/" in line][:60])
        entry = report["containers"][key]
        entry["tracebacks_not_explained_by_connection_close"] = (
            entry["traceback_lines"] - entry["connection_close_error_blocks"])
        return text

    state = {"api": None, "cookie": None}

    def http(records, method, path, body=None, files=None, api=None):
        headers = {"Cookie": state["cookie"]}
        data = None
        if files is not None:
            boundary = "----fwrecov" + uuid4().hex
            name, filename, content, kind = files
            data = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"; filename=\"{filename}\"\r\n"
                    f"Content-Type: {kind}\r\n\r\n").encode() + content + f"\r\n--{boundary}--\r\n".encode()
            headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
        elif body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        req = request.Request((api or state["api"]) + path, data=data, method=method, headers=headers)
        try:
            with request.urlopen(req, timeout=90) as response:
                content, status = response.read(), response.status
        except error.HTTPError as exc:
            content, status = exc.read(), exc.code
        records.append(dict(method=method, path=path.split("?")[0], query=path.partition("?")[2], status=status))
        try:
            return status, json.loads(content)
        except ValueError:
            return status, content[:300].decode("utf-8", "replace")

    def wait_task(task_id, limit=300):
        start_time = time.monotonic()
        seen, task = [], None
        while time.monotonic() - start_time < limit:
            _, task = http([], "GET", f"/api/spatial-calc/tasks/{task_id}")
            status = str(task.get("status", "")).upper().split(".")[-1]
            if not seen or seen[-1] != status:
                seen.append(status)
            if status in ("COMPLETED", "FAILED", "CANCELLED"):
                break
            time.sleep(0.5)
        return task, seen, round(time.monotonic() - start_time, 1)

    def task_summary(task_id, task, seen, seconds):
        result = task.get("result") or {}
        row = psql("select name, status, coalesce(left(error, 200), ''), result->>'celery_task_id' "
                   f"from background_tasks where id = '{task_id}'").split("|")
        keep = ("status", "phase", "progress", "message", "members_created", "extracted_count", "schedule_matched",
                "data_committed", "calculation_completed", "calculation", "error_code", "step", "total_pages",
                "unclassified_pages", "gate_verdict", "warning")
        summary = dict(task_id=task_id, http_status_sequence=seen, seconds=seconds,
                       final_status=str(task.get("status", "")).upper().split(".")[-1], error=task.get("error"),
                       result={key: result.get(key) for key in keep if key in result},
                       result_keys=sorted(result.keys()),
                       warning_codes=[w.get("code") for w in (result.get("warnings") or []) if isinstance(w, dict)],
                       pages=result.get("pages"),
                       db_row=dict(name=row[0], status=row[1], error=row[2], celery_task_id=row[3] if len(row) > 3 else None))
        return summary

    def run_task(records, label, method, path, body=None, files=None, expect_post=202):
        status, accepted = http(records, method, path, body=body, files=files)
        entry = dict(label=label, post_status=status,
                     accepted={k: v for k, v in accepted.items() if k != "cached_page_roles"}
                     if isinstance(accepted, dict) else accepted)
        assert status == expect_post, (label, status, accepted)
        if status != 202:
            return entry
        task, seen, seconds = wait_task(accepted["task_id"])
        entry.update(task_summary(accepted["task_id"], task, seen, seconds))
        return entry

    def db_counts(project_id):
        counts = dict(zip(
            ("members", "members_confirmed", "calculation_reasons", "anchors", "snapshots", "member_schedules",
             "drawings", "import_sessions", "import_candidates", "calculation_histories"),
            psql(f"""select
                (select count(*) from members m join floors f on f.id = m.floor_id where f.project_id = '{project_id}'),
                (select count(*) from members m join floors f on f.id = m.floor_id where f.project_id = '{project_id}' and m.is_confirmed),
                (select count(*) from calculation_reasons r join members m on m.id = r.member_id join floors f on f.id = m.floor_id where f.project_id = '{project_id}'),
                (select count(*) from anchors where project_id = '{project_id}'),
                (select count(*) from snapshots where project_id = '{project_id}'),
                (select count(*) from member_schedules where project_id = '{project_id}'),
                (select count(*) from drawings where project_id = '{project_id}'),
                (select count(*) from import_sessions where project_id = '{project_id}'),
                (select count(*) from import_candidates c join import_sessions s on s.id = c.session_id where s.project_id = '{project_id}'),
                (select count(*) from calculation_histories where project_id = '{project_id}')""").split("|")))
        counts = {key: int(value) for key, value in counts.items()}
        rows = psql("select f.name, m.type, count(*) from members m join floors f on f.id = m.floor_id "
                    f"where f.project_id = '{project_id}' group by 1, 2 order by 1, 2")
        counts["members_by_floor_type"] = [line.split("|") for line in rows.splitlines() if line]
        return counts

    def worker_evidence(log_text, entries):
        """Map HTTP steps to worker log lines. The background_tasks row no longer carries the Celery id once
        the task has finished, so steps are matched by order of arrival and checked by task name."""
        lines = log_text.splitlines()
        arrivals = []
        for line in lines:
            hit = re.search(r"Task ([\w.]+)\[([0-9a-f-]{36})\] received", line)
            if hit:
                arrivals.append(hit.groups())
        assert len(arrivals) == len(entries), (len(arrivals), len(entries))
        names = ("import_ai_layout", "import_ai_batch", "classify_drawing_pages")
        pending = list(arrivals)
        evidence = []
        for entry in entries:
            expected = next(name for name in names if name in entry["label"])
            index = next(i for i, item in enumerate(pending) if item[0] == expected)
            assert index <= 1, "arrival order does not match the HTTP steps"
            task_name, task_id = pending.pop(index)
            finished = [l for l in lines if re.search(re.escape(f"[{task_id}]") + r" (succeeded|raised|retry)", l)]
            child = re.search(r"/(ForkPoolWorker-\d+)\]", finished[0]) if finished else None
            seconds = re.search(r"succeeded in ([\d.]+)s", finished[0]) if finished else None
            evidence.append(dict(label=entry["label"], celery_task_id=task_id, task_name=task_name,
                                 outcome=("succeeded" if finished and " succeeded " in finished[0]
                                          else ("raised" if finished else "missing")),
                                 pool_child=child.group(1) if child else None,
                                 seconds=round(float(seconds.group(1)), 2) if seconds else None))
        return evidence

    try:
        sh(["docker", "network", "create", "--internal", NETWORK])
        report["network_internal"] = sh(["docker", "network", "inspect", NETWORK, "--format", "{{.Internal}}"]) == "true"
        assert report["network_internal"]
        start("db", ["docker", "run", "-d", "--pull", "never", "--name", NAMES["db"], "--network", NETWORK,
                     "--tmpfs", "/var/lib/postgresql/data",
                     "-e", "POSTGRES_USER=postgres", "-e", "POSTGRES_PASSWORD=synthetic-only",
                     "-e", f"POSTGRES_DB={DB_NAME}", DB_IMAGE])
        start("redis", ["docker", "run", "-d", "--pull", "never", "--name", NAMES["redis"], "--network", NETWORK,
                        REDIS_IMAGE, "redis-server", "--save", "", "--appendonly", "no"])
        for _ in range(120):
            ok = subprocess.run(["docker", "exec", NAMES["db"], "psql", "-U", "postgres", "-d", DB_NAME, "-h",
                                 "127.0.0.1", "-c", "select 1"], capture_output=True)
            if ok.returncode == 0:
                break
            time.sleep(1)
        else:
            raise RuntimeError("disposable DB not ready")
        time.sleep(3)

        # ---------- phase A: compose-equivalent API + prefork worker, no provider key anywhere ----------
        phase = report["phases"]["A"] = dict(description="use_mock via HTTP; non-mock tasks without any key", http=[])
        start("api", base(allow_mock=True) + ["-d", "--name", NAMES["api"], IMAGE,
                                              "uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000"])
        state["api"], phase["health"] = wait_health("api")
        phase["alembic_version"] = psql("select version_num from alembic_version")
        start("worker-a", base() + ["-d", "--name", NAMES["worker-a"], IMAGE,
                                    "celery", "-A", "src.celery_app:celery_app", "worker", "--loglevel=info", "--concurrency=2"])
        wait_worker("worker-a")
        sh(base() + ["--rm", "--name", NAMES["api-default"], "--entrypoint", "python", IMAGE, "-B", "mock_import_support.py", "seed"])
        report["synthetic_pdf"] = json.loads(sh(base() + ["--rm", "--name", NAMES["api-default"], "--entrypoint", "python",
                                                          IMAGE, "-B", "mock_import_support.py", "make-pdf"]).splitlines()[-1])
        guard_public_project(report)
        pdf = (proof / "synthetic-4p.pdf").read_bytes()
        assert hashlib.sha256(pdf).hexdigest() == report["synthetic_pdf"]["sha256"]
        fixture = json.loads((proof / "fixture-private.json").read_text())
        state["cookie"] = "; ".join(key + "=" + value for key, value in fixture["cookies"].items())
        report["fixture_ids"] = {key: value for key, value in fixture.items() if key != "cookies"}
        phase["versions"] = json.loads(sh(["docker", "exec", NAMES["worker-a"], "python", "-B", "mock_import_support.py", "versions"]))
        stats = json.loads(sh(["docker", "exec", NAMES["worker-a"], "celery", "-A", "src.celery_app:celery_app",
                               "inspect", "stats", "--json"]))
        node = next(iter(stats.values()))
        phase["pool"] = {key: node["pool"].get(key) for key in ("implementation", "max-concurrency", "processes")}
        registered = json.loads(sh(["docker", "exec", NAMES["worker-a"], "celery", "-A", "src.celery_app:celery_app",
                                    "inspect", "registered", "--json"]))
        phase["registered"] = sorted(next(iter(registered.values())))
        pa, fa = fixture["project_a"], fixture["floor_a"]
        steps = phase["steps"] = []

        # A1: use_mock import through HTTP with a synthetic PDF attached (mock ignores the bytes)
        steps.append(run_task(phase["http"], "A1 import_ai_layout use_mock=true (file attached, replace)", "POST",
                              f"/api/projects/{pa}/floors/{fa}/import/ai?use_mock=true&mode=replace",
                              files=("file", "synthetic-4p.pdf", pdf, "application/pdf")))
        phase["db_after_A1"] = db_counts(pa)
        assert steps[-1]["final_status"] == "COMPLETED", steps[-1]
        assert phase["db_after_A1"]["members"] >= 1
        # A1b: same mock import without a file (UI path when no file is chosen), append
        steps.append(run_task(phase["http"], "A1b import_ai_layout use_mock=true (no file, append)", "POST",
                              f"/api/projects/{pa}/floors/{fa}/import/ai?use_mock=true&mode=append"))
        phase["db_after_A1b"] = db_counts(pa)
        # A2: inspect + store the synthetic drawing through HTTP
        status, inspected = http(phase["http"], "POST", f"/api/projects/{pa}/floors/{fa}/import/ai/inspect",
                                 files=("file", "synthetic-4p.pdf", pdf, "application/pdf"))
        phase["inspect"] = dict(status=status, body=inspected)
        status, drawing = http(phase["http"], "POST", f"/api/projects/{pa}/drawings",
                               files=("file", "synthetic-4p.pdf", pdf, "application/pdf"))
        assert status == 200, drawing
        drawing_a = str(drawing["id"])
        phase["drawing_upload"] = dict(status=status, drawing_id=drawing_a, page_count=drawing.get("page_count"),
                                       mime=drawing.get("mime"))
        # A3-A5: the three tasks without any provider key (how far each goes)
        steps.append(run_task(phase["http"], "A3 classify_drawing_pages without key", "POST",
                              f"/api/projects/{pa}/drawings/{drawing_a}/classify-pages"))
        steps.append(run_task(phase["http"], "A4 import_ai_layout use_mock=false without key (drawing_id, page 2, append)", "POST",
                              f"/api/projects/{pa}/floors/{fa}/import/ai?drawing_id={drawing_a}&page=2&mode=append"))
        steps.append(run_task(phase["http"], "A5 import_ai_batch without key", "POST",
                              f"/api/projects/{pa}/floors/{fa}/import/ai/batch",
                              body=dict(drawing_id=drawing_a, mode="append",
                                        pages=[dict(page=1, role="SCHEDULE"), dict(page=2, role="FLOOR_PLAN")])))
        phase["db_after_no_key_steps"] = db_counts(pa)
        phase["no_key_steps_left_members_unchanged"] = (
            phase["db_after_no_key_steps"]["members"] == phase["db_after_A1b"]["members"])
        phase["page_roles_after_no_key_classify"] = json.loads(
            psql(f"select coalesce(page_roles::text, 'null') from drawings where id = '{drawing_a}'"))
        # A6: API with the default setting (ALLOW_MOCK_AI_IMPORT unset, like the public stack) must refuse use_mock
        start("api-default", base(allow_mock=False) + ["-d", "--name", NAMES["api-default"], IMAGE,
                                                       "uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000"])
        default_api, _ = wait_health("api-default")
        before = int(psql("select count(*) from background_tasks"))
        status, refused = http(phase["http"], "POST", f"/api/projects/{pa}/floors/{fa}/import/ai?use_mock=true",
                               api=default_api)
        phase["use_mock_with_default_setting"] = dict(
            status=status, body=json.dumps(refused, ensure_ascii=False)[:400],
            background_tasks_added=int(psql("select count(*) from background_tasks")) - before)
        assert status == 403
        save_logs("api-default")
        sh(["docker", "rm", "-f", NAMES["api-default"]], check=False)
        time.sleep(2)
        stats = json.loads(sh(["docker", "exec", NAMES["worker-a"], "celery", "-A", "src.celery_app:celery_app",
                               "inspect", "stats", "--json"]))
        phase["pool_after"] = next(iter(stats.values()))["pool"].get("processes")
        phase["pool_children_unchanged"] = phase["pool_after"] == phase["pool"]["processes"]
        phase["uploads_tmp_left"] = sorted(p.name for p in uploads.glob("import_*.tmp"))
        log_a = save_logs("worker-a")
        phase["worker_evidence"] = worker_evidence(log_a, steps)
        assert all(item["outcome"] == "succeeded" and item["pool_child"] for item in phase["worker_evidence"])
        phase["worker_task_log"] = [line[:200] for line in log_a.splitlines()
                                    if re.search(r"Task .*(received|succeeded|raised|retry)", line)]
        phase["status"] = "passed"
        RESULT.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n")
        sh(["docker", "rm", "-f", NAMES["worker-a"]], check=False)

        # ---------- phase B: prefork worker with a synthetic outbound transport ----------
        phase = report["phases"]["B"] = dict(
            description="non-mock code path end to end; provider replaced by an in-process synthetic responder",
            env_ai_keys_empty=True, provider_key="synthetic organization setting in disposable DB", http=[])
        phase["org_key"] = json.loads(sh(base() + ["--rm", "--name", NAMES["api-default"], "--entrypoint", "python", IMAGE,
                                                   "-B", "mock_import_support.py", "seed-org-key"]).splitlines()[-1])
        start("worker-b", base() + ["-d", "--name", NAMES["worker-b"], IMAGE,
                                    "python", "-B", "mock_import_support.py", "worker-synthetic-prefork"])
        wait_worker("worker-b")
        stats = json.loads(sh(["docker", "exec", NAMES["worker-b"], "celery", "-A", "src.celery_app:celery_app",
                               "inspect", "stats", "--json"]))
        node = next(iter(stats.values()))
        phase["pool"] = {key: node["pool"].get(key) for key in ("implementation", "max-concurrency", "processes")}
        pb, f1, f2 = fixture["project_b"], fixture["floor_b1"], fixture["floor_b2"]
        steps = phase["steps"] = []
        requests_path = proof / "requests.jsonl"

        def calls_since(offset):
            lines = requests_path.read_text().splitlines() if requests_path.exists() else []
            return [json.loads(line) for line in lines[offset:]], len(lines)

        status, drawing = http(phase["http"], "POST", f"/api/projects/{pb}/drawings",
                               files=("file", "synthetic-4p.pdf", pdf, "application/pdf"))
        assert status == 200, drawing
        drawing_b = str(drawing["id"])
        phase["drawing_upload"] = dict(status=status, drawing_id=drawing_b, page_count=drawing.get("page_count"))
        offset = 0
        phase["db_connections_before_steps"] = db_connections()

        def step(label, method, path, body=None, files=None):
            nonlocal offset
            entry = run_task(phase["http"], label, method, path, body=body, files=files)
            time.sleep(0.5)
            entry["db_connections_after"] = db_connections()
            calls, offset = calls_since(offset)
            entry["synthetic_calls"] = [dict(kind=c["kind"], page=c["page_detected"], model=c["model"], pid=c["pid"])
                                        for c in calls]
            entry["db_counts"] = db_counts(pb)
            steps.append(entry)
            return entry

        # B1: page classification
        b1 = step("B1 classify_drawing_pages", "POST", f"/api/projects/{pb}/drawings/{drawing_b}/classify-pages")
        phase["page_roles_saved"] = json.loads(
            psql(f"select coalesce(page_roles::text, 'null') from drawings where id = '{drawing_b}'"))
        assert b1["final_status"] == "COMPLETED" and b1["result"].get("status") == "success", b1
        assert [p["role"] for p in phase["page_roles_saved"]] == ["SCHEDULE", "FLOOR_PLAN", "FLOOR_PLAN", "COVER_OR_NOTES"]
        # B2: single-page import from the stored drawing (schedule table still empty)
        b2 = step("B2 import_ai_layout stored drawing page 2 -> 1F (replace)", "POST",
                  f"/api/projects/{pb}/floors/{f1}/import/ai?drawing_id={drawing_b}&page=2&mode=replace")
        assert b2["final_status"] == "COMPLETED" and b2["db_counts"]["members"] >= 1, b2
        # B3: a non-plan page must be rejected by the validation gate without touching the DB
        members_before = b2["db_counts"]["members"]
        b3 = step("B3 import_ai_layout stored drawing page 1 (schedule page) -> gate reject", "POST",
                  f"/api/projects/{pb}/floors/{f1}/import/ai?drawing_id={drawing_b}&page=1&mode=replace")
        assert b3["final_status"] == "FAILED" and b3["db_counts"]["members"] == members_before, b3
        # B4: batch import: schedule page first, then two plan pages on two floors, one final calculation
        b4 = step("B4 import_ai_batch pages 1(SCHEDULE) 2(1F) 3(2F) replace", "POST",
                  f"/api/projects/{pb}/floors/{f1}/import/ai/batch",
                  body=dict(drawing_id=drawing_b, mode="replace",
                            pages=[dict(page=1, role="SCHEDULE"), dict(page=2, role="FLOOR_PLAN", floor_id=f1),
                                   dict(page=3, role="FLOOR_PLAN", floor_id=f2)]))
        assert b4["final_status"] == "COMPLETED", b4
        assert b4["db_counts"]["member_schedules"] >= 1 and b4["db_counts"]["members"] >= 2, b4
        # B5: direct upload (no stored drawing): temporary input written by the API, removed by the worker
        b5 = step("B5 import_ai_layout direct upload page 3 -> 2F (append)", "POST",
                  f"/api/projects/{pb}/floors/{f2}/import/ai?page=3&mode=append",
                  files=("file", "synthetic-4p.pdf", pdf, "application/pdf"))
        assert b5["final_status"] == "COMPLETED", b5
        # B6: repeat classification three times: does the connection-close error at task end accumulate DB sessions?
        for round_number in (1, 2, 3):
            again = step(f"B6 classify_drawing_pages repeat {round_number}", "POST",
                         f"/api/projects/{pb}/drawings/{drawing_b}/classify-pages")
            assert again["final_status"] == "COMPLETED", again
        phase["db_connections_after_repeats"] = db_connections()
        # B7: two tasks in flight at once (classification on project B + use_mock import on project A)
        status_1, accepted_1 = http(phase["http"], "POST", f"/api/projects/{pb}/drawings/{drawing_b}/classify-pages")
        status_2, accepted_2 = http(phase["http"], "POST",
                                    f"/api/projects/{fixture['project_a']}/floors/{fixture['floor_a']}/import/ai?use_mock=true&mode=append")
        assert status_1 == 202 and status_2 == 202, (accepted_1, accepted_2)
        for label, accepted in (("B7a concurrent classify_drawing_pages", accepted_1),
                                ("B7b concurrent import_ai_layout use_mock=true", accepted_2)):
            task, seen, seconds = wait_task(accepted["task_id"])
            entry = dict(label=label, post_status=202)
            entry.update(task_summary(accepted["task_id"], task, seen, seconds))
            assert entry["final_status"] == "COMPLETED", entry
            steps.append(entry)
        time.sleep(0.5)
        _, offset = calls_since(offset)
        phase["db_connections_end"] = db_connections()
        phase["uploads_tmp_left"] = sorted(p.name for p in uploads.glob("import_*.tmp"))
        phase["member_input_state"] = [line.split("|") for line in psql(
            "select f.name, m.type, m.name, m.is_confirmed, m.width, m.depth, m.height "
            "from members m join floors f on f.id = m.floor_id "
            f"where f.project_id = '{pb}' order by 1, 2, 3").splitlines() if line]
        phase["member_schedule_rows"] = [line.split("|") for line in psql(
            f"select * from (select to_jsonb(s) - 'id' - 'project_id' - 'created_at' - 'updated_at' as j "
            f"from member_schedules s where project_id = '{pb}') t limit 20").splitlines() if line][:20]
        all_calls, _ = calls_since(0)
        phase["synthetic_transport_calls"] = len(all_calls)
        phase["transport_pids"] = sorted({c["pid"] for c in all_calls})
        phase["transport_pids_are_pool_children"] = set(phase["transport_pids"]) <= set(phase["pool"]["processes"])
        phase["all_calls_used_synthetic_key"] = all(c["api_key_is_synthetic"] for c in all_calls)
        shapes = {}
        for call in all_calls:
            shape = {key: call[key] for key in (
                "endpoint", "anthropic_version", "header_names", "top_level_keys", "model", "max_tokens", "stream",
                "output_config_keys", "effort", "format_type", "schema_embedded_in_prompt", "content_block_types",
                "media_type", "pdf_text_evidence_in_prompt")}
            slot = shapes.setdefault(call["kind"], dict(count=0, shape=shape, image_sizes=[], system_chars=[],
                                                        user_text_chars=[], consistent=True))
            slot["count"] += 1
            slot["consistent"] = slot["consistent"] and slot["shape"] == shape
            for key, target in (("image_size", "image_sizes"), ("system_chars", "system_chars"),
                                ("user_text_chars", "user_text_chars")):
                if call[key] not in slot[target]:
                    slot[target].append(call[key])
        phase["request_shapes_as_built_by_code"] = shapes
        stats = json.loads(sh(["docker", "exec", NAMES["worker-b"], "celery", "-A", "src.celery_app:celery_app",
                               "inspect", "stats", "--json"]))
        phase["pool_after"] = next(iter(stats.values()))["pool"].get("processes")
        phase["pool_children_unchanged"] = phase["pool_after"] == phase["pool"]["processes"]
        time.sleep(2)
        log_b = save_logs("worker-b")
        save_logs("api")
        phase["worker_evidence"] = worker_evidence(log_b, steps)
        phase["worker_task_log"] = [line[:200] for line in log_b.splitlines()
                                    if re.search(r"Task .*(received|succeeded|raised|retry)", line)]
        assert all(item["outcome"] == "succeeded" and item["pool_child"] for item in phase["worker_evidence"])
        phase["pool_children_that_finished_tasks"] = sorted({item["pool_child"] for item in phase["worker_evidence"]})
        phase["status"] = "passed"
    except BaseException as exc:
        report["error"] = f"{type(exc).__name__}: {str(exc)[:2500]}"
        for key in ("api", "worker-a", "worker-b", "api-default"):
            if key not in report["containers"] and subprocess.run(
                    ["docker", "inspect", NAMES[key]], capture_output=True).returncode == 0:
                try:
                    save_logs(key)
                except Exception:  # noqa: BLE001 - evidence collection must not mask the first error
                    pass
    finally:
        remove_own()
        assert NETWORK.startswith("fwrecov-import-")
        subprocess.run(["docker", "network", "rm", NETWORK], capture_output=True, timeout=60)
        report["frozen_unchanged"] = original == source_hashes(frozen)
        report["fixed_matches_worktree_after"] = original == source_hashes(ROOT / "backend")
        shutil.rmtree(work, ignore_errors=True)
        names = sh(["docker", "ps", "-a", "--format", "{{.Names}}"]).splitlines()
        nets = sh(["docker", "network", "ls", "--format", "{{.Name}}"]).splitlines()
        report["cleanup"] = dict(containers_left=[n for n in names if n.startswith("fwrecov-import-")],
                                 networks_left=[n for n in nets if n.startswith("fwrecov-import-")],
                                 workspace_removed=not work.exists())
        report["compose_project_members_after"] = sorted(sh(
            ["docker", "ps", "-a", "--filter", "label=com.docker.compose.project=formwork-cad",
             "--format", "{{.Names}}"]).splitlines())
        report["public_after"] = public_state()
        report["public_unchanged"] = report["public_before"] == report["public_after"]
        report["image_tag_still_matches"] = sh(["docker", "image", "inspect", IMAGE, "--format", "{{.Id}}"]) == report["image_id"]
        report["finished_at_utc"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        RESULT.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n")
    brief = {key: value for key, value in report.items() if key not in ("phases", "containers")}
    brief["phase_status"] = {key: value.get("status", "incomplete") for key, value in report["phases"].items()}
    print(json.dumps(brief, ensure_ascii=False, indent=1))
    return 0 if all(v == "passed" for v in brief["phase_status"].values()) and len(brief["phase_status"]) == 2 \
        and "error" not in report else 1


if __name__ == "__main__":
    sys.exit(main())
