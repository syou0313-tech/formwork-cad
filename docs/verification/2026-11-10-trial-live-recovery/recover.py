"""Finish the interrupted 2026-11-10 public release (recovery after the Codex usage limit).

State before this script:
  - API runs the unpatched candidate image (kombu 5.7.0 + redis-py 5.0.1): it serves reads
    but cannot enqueue Celery work (kombu.exceptions.VersionMismatch).
  - The worker crash-loops on the same mismatch.
  - The old frontend image is still serving.
  - The database is already migrated to 20261110_local_trial_workflow.

Order (v2, after the adversarial review): worker -> API -> frontend.
The worker is down anyway, so the kombu-pinned image is first proven against the real
Redis/DB/env/bind mount with zero public impact, before the healthy API is touched.

Rules:
  - only `docker compose up -d --no-deps --no-build <one service>`; never a bare `up -d`,
    `--build`, `--remove-orphans`, `stop` or `down` (a bare `up -d` would recreate ngrok).
  - never recreates DB/Redis/ngrok, never downgrades or writes SQL, never sends AI requests,
    never prints credential values (hashes only).
  - no isolated test containers may exist while this runs: images committed from the live
    db/redis carry the compose project label and would be mistaken for the live services.

Usage:
  recover.py --check                              # preflight only, changes nothing
  recover.py --apply --trial-flag disable|keep    # the user's approved recovery
"""
import argparse
import datetime
import gzip
import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
LIVE = ROOT / "docs/verification/2026-11-10-trial-live"
RELEASE = Path("/home/syou/backups/formwork-cad/trial-live-20261110-0645")
PRIVATE = Path("/home/syou/backups/formwork-cad/trial-live-recovery-20261110")
FIXED_SOURCE = RELEASE / "source/backend"
DC = ["docker", "compose", "-f", str(ROOT / "docker-compose.dev.yml")]
PROJECT_LABEL = "com.docker.compose.project=formwork-cad"
SERVICES = ("backend", "celery", "frontend", "db", "redis", "ngrok")
ORG = "0d78d371-6941-430b-a444-4bf818a7e233"
HEAD = "20261110_local_trial_workflow"
FIXED_TAG = "formwork-cad-backend:trial-live-fixed-20261110"
FIXED_ID = "sha256:e56384681c74acd3b384e06201471cb471d88ff547b14c3d013e01cbd015901b"
UNPATCHED_TAG = "formwork-cad-backend:trial-live-20261110"
UNPATCHED_ID = "sha256:795c5e1aa27f5aa6b5825d329fe90b5c46d107cae3294e880a41f624de7ef6f6"
FRONTEND_TAG = "formwork-cad-frontend:trial-live-20261110"
FRONTEND_ID = "sha256:6bc73ce58dfc4df28e3291328af4f596dc2b9ba3f5b7e68306173050d3ecc43a"
OLD_FRONTEND_TAG = "formwork-cad-frontend:before-trial-20261110"
OLD_FRONTEND_ID = "sha256:88125808b8e45be177f50bd6ccdd9c22ca3774823b17d56bf317bfe9eb703822"
TASKS = ["calculate_project_geometries", "classify_drawing_pages", "export_project_excel",
         "import_ai_batch", "import_ai_layout", "local_trial.execute"]
LOCAL_API = "http://127.0.0.1:8800/api/health"
LOCAL_PROXY = "http://127.0.0.1:3800/api/health"
LOCAL_LOGIN = "http://127.0.0.1:3800/login"
PUBLIC_HEALTH = "https://regular-varsity-reverend.ngrok-free.dev/api/health"
DIRECTORIES = ("src", "tests", "alembic", "scripts")
FILES = ("pytest.ini", "pyproject.toml", "alembic.ini", "requirements.txt", "Dockerfile", "entrypoint.sh")
FLAG_LINES = r"(?m)^LOCAL_TRIAL_(LIVE_ENABLED|ENV_ORGANIZATION_ID)=.*\n?"
BACKUP_TABLES = ("members", "drawings", "projects", "users", "organizations", "background_tasks")
PING = ["docker", "exec", "formwork-celery-dev", "celery", "-A", "src.celery_app:celery_app",
        "inspect", "ping", "--timeout", "3"]
MANUAL = {
    "backend": f"docker tag {UNPATCHED_TAG} formwork-cad-backend:latest && docker compose -f {ROOT}/docker-compose.dev.yml up -d --no-deps --no-build backend",
    "frontend": f"docker tag {OLD_FRONTEND_TAG} formwork-cad-frontend:latest && docker compose -f {ROOT}/docker-compose.dev.yml up -d --no-deps --no-build frontend",
}


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def say(**event):
    print(json.dumps(event, ensure_ascii=False), flush=True)


def command(args, **kwargs):
    return subprocess.run(args, check=True, capture_output=True, text=True, **kwargs).stdout.strip()


def query(sql):
    return command(["docker", "exec", "formwork-db-dev", "psql", "-X", "-q", "-U", "postgres",
                    "-d", "formwork_dev", "-At", "-v", "ON_ERROR_STOP=1", "-c", sql])


def redis(*args):
    return command(["docker", "exec", "formwork-redis-dev", "redis-cli", *args])


def image_id(reference):
    return command(["docker", "image", "inspect", reference, "--format", "{{.Id}}"])


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def service(name):
    raw = json.loads(command(["docker", "inspect", "--format", "{{json .}}", "formwork-" + name + "-dev"]))
    state = raw["State"]
    return {"id": raw["Id"], "image": raw["Image"], "started_at": state["StartedAt"],
            "running": state["Running"], "restarting": state["Restarting"],
            "restart_count": raw["RestartCount"], "health": state.get("Health", {}).get("Status")}


def identity(names):
    result = {}
    for name in names:
        item = service(name)
        result[name] = {key: item[key] for key in ("id", "image", "started_at")}
    return result


def crashed(name):
    item = service(name)
    return item["restart_count"] >= 1 or not (item["running"] or item["restarting"])


def project_containers():
    """Every container compose would treat as part of the live project (running or not)."""
    rows = command(["docker", "ps", "-a", "--no-trunc", "--filter", "label=" + PROJECT_LABEL,
                    "--format", "{{.ID}} {{.Names}}"]).splitlines()
    return dict(row.split(" ", 1) for row in rows if row)


def only_live_containers():
    expected = {service(name)["id"]: "formwork-" + name + "-dev" for name in SERVICES}
    return project_containers() == expected


def fingerprints(container):
    """Hashes only. Proves the credentials and endpoints seen by the process did not change."""
    code = '''import hashlib,json
from src.config import settings
print(json.dumps({name:hashlib.sha256(str(getattr(settings,name)).encode()).hexdigest()
 for name in ['JWT_SECRET_KEY','ANTHROPIC_API_KEY','ANTHROPIC_API_KEY_EXPIRES_AT','GEMINI_API_KEY',
              'AI_PROVIDER','DATABASE_URL','REDIS_URL']}))
'''
    return json.loads(command(["docker", "exec", "-i", container, "python", "-"], input=code).splitlines()[-1])


def runtime_settings(container):
    """Non-secret switches only."""
    code = ("import json; from src.config import settings; "
            "print(json.dumps({'enabled':settings.LOCAL_TRIAL_LIVE_ENABLED,"
            "'organization_id':settings.LOCAL_TRIAL_ENV_ORGANIZATION_ID,'ai_provider':settings.AI_PROVIDER}))")
    return json.loads(command(["docker", "exec", container, "python", "-c", code]).splitlines()[-1])


def http(url):
    with urlopen(Request(url, headers={"ngrok-skip-browser-warning": "true"}), timeout=10) as response:
        return {"status": response.status, "body": json.loads(response.read())}


def ok(url):
    return http(url)["status"] == 200


def source_hashes(root):
    paths = [root / name for name in FILES]
    paths += [p for name in DIRECTORIES for p in (root / name).rglob("*")
              if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"]
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(paths)}


def newest_source_mtime(root):
    paths = [root / name for name in FILES]
    paths += [p for name in DIRECTORIES for p in (root / name).rglob("*")
              if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"]
    return max(p.stat().st_mtime for p in paths)


def queue_state():
    lists = {}
    for key in redis("--scan").split():
        if redis("type", key) == "list":
            lists[key] = int(redis("llen", key))
    return {"list_keys": lists, "queued": sum(lists.values()), "unacked": int(redis("hlen", "unacked")),
            "db_tasks": int(query("SELECT count(*) FROM background_tasks WHERE status::text IN ('PENDING','RUNNING')"))}


def recent_api_requests(minutes):
    raw = subprocess.run(["docker", "logs", "--since", f"{minutes}m", "formwork-backend-dev"],
                         capture_output=True, text=True)
    pattern = re.compile(r'"(GET|POST|PUT|PATCH|DELETE) /api/(?!health)')
    return sum(1 for line in (raw.stdout + raw.stderr).splitlines() if pattern.search(line))


def env_differs_only_in_trial_flags():
    strip = lambda raw: re.sub(FLAG_LINES, "", raw.decode("utf-8")).rstrip("\n")
    return strip((ROOT / "backend/.env.anthropic").read_bytes()) == strip((RELEASE / "previous.env.anthropic").read_bytes())


def dump_summary(path):
    """Row counts per table and the migration head stored in a plain pg_dump (no row content kept)."""
    counts, version, current = {}, None, None
    with gzip.open(path, "rt", encoding="utf-8", errors="replace") as stream:
        for line in stream:
            if current is None:
                match = re.match(r"COPY public\.(\w+) \(", line)
                if match and line.rstrip().endswith("FROM stdin;"):
                    current = match.group(1)
                    counts.setdefault(current, 0)
            elif line == "\\.\n":
                current = None
            else:
                counts[current] += 1
                if current == "alembic_version":
                    version = line.strip()
    return {"alembic_version": version, "rows": {table: counts.get(table) for table in BACKUP_TABLES}}


def live_summary():
    return {"alembic_version": query("SELECT version_num FROM alembic_version"),
            "rows": {table: int(query(f"SELECT count(*) FROM {table}")) for table in BACKUP_TABLES}}


def wait(predicate, seconds, interval=2, give_up=None):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if predicate():
                return True
        except (subprocess.SubprocessError, OSError, ValueError, KeyError):
            pass
        try:
            if give_up and give_up():
                return False
        except (subprocess.SubprocessError, OSError, ValueError, KeyError):
            pass
        time.sleep(interval)
    return False


def preflight(arguments):
    """Collect every unmet precondition instead of stopping at the first one."""
    problems, facts = [], {}

    def expect(condition, message):
        if not condition:
            problems.append(message)

    images = {"fixed": (FIXED_TAG, FIXED_ID), "unpatched": (UNPATCHED_TAG, UNPATCHED_ID),
              "frontend": (FRONTEND_TAG, FRONTEND_ID), "old_frontend": (OLD_FRONTEND_TAG, OLD_FRONTEND_ID)}
    for name, (tag, expected) in images.items():
        try:
            expect(image_id(tag) == expected, f"image {tag} is not {expected}")
        except subprocess.SubprocessError:
            problems.append(f"image {tag} is missing")

    facts["project_containers"] = project_containers()
    expect(only_live_containers(), "a container other than the six live ones carries the compose project label "
                                   "(an isolated test container would be mistaken for the live db/redis)")

    full = OUT / "backend-full-fixed-result.json"
    if full.exists():
        result = json.loads(full.read_text())
        facts["full_tests"] = {"exit_code": result.get("exit_code"), "test_suites": result.get("test_suites"),
                               "image_id": result.get("image_id")}
        expect(result.get("exit_code") == 0, "full backend tests on the fixed image did not exit 0")
        expect(result.get("image_id") == FIXED_ID, "full backend tests ran on a different image")
        expect(all(result.get(key) for key in ("fixed_unchanged", "frozen_unchanged", "current_matches_fixed",
                                                "repo_contract_unchanged", "image_tag_still_matches",
                                                "owned_services_removed")),
               "full backend test integrity flags are not all true")
    else:
        problems.append("full backend test result on the fixed image is missing")

    boot = OUT / "isolated-boot.log"
    boot_text = boot.read_text() if boot.exists() else ""
    expect(" ready." in boot_text and "pong" in boot_text and "published True" in boot_text
           and "unregistered task of type" in boot_text, "isolated worker boot evidence is incomplete")
    e2e = OUT / "e2e-fixed-image-result.json"
    e2e_result = json.loads(e2e.read_text()) if e2e.exists() else {}
    phases = {key: value.get("status") for key, value in e2e_result.get("phases", {}).items()}
    expect(phases == {"A": "passed", "B": "passed"} and e2e_result.get("image_id") == FIXED_ID
           and e2e_result.get("real_provider_requests") == 0 and e2e_result.get("public_unchanged") is True,
           "isolated HTTP -> Redis -> prefork worker evidence on the fixed image is missing")

    fixed, current = source_hashes(FIXED_SOURCE), source_hashes(ROOT / "backend")
    facts["backend_source_files"] = len(current)
    expect(fixed == current, "backend working tree differs from the verified fixed copy")
    frontend_expected = json.loads((LIVE / "frontend-source-match.json").read_text())["source_hashes"]
    changed = [name for name, digest in frontend_expected.items()
               if not (ROOT / "frontend" / name).is_file() or sha256_file(ROOT / "frontend" / name) != digest]
    facts["frontend_source_files"] = len(frontend_expected)
    expect(not changed, f"frontend sources differ from the built image inputs: {changed[:5]}")

    facts["schema"] = query("SELECT version_num FROM alembic_version")
    expect(facts["schema"] == HEAD, "database is not at the expected migration head")
    facts["queue"] = queue_state()
    expect(facts["queue"]["queued"] == 0 and facts["queue"]["unacked"] == 0 and facts["queue"]["db_tasks"] == 0,
           "a task is queued, unacknowledged or running")

    facts["before"] = {name: service(name) for name in SERVICES}
    before = facts["before"]
    expect(before["backend"]["running"] and before["backend"]["health"] == "healthy", "API is not healthy before the change")
    expect(before["backend"]["image"] in (UNPATCHED_ID, FIXED_ID), "API runs an unexpected image")
    expect(before["frontend"]["image"] in (OLD_FRONTEND_ID, FRONTEND_ID), "frontend runs an unexpected image")
    expect(all(before[name]["running"] for name in ("db", "redis", "ngrok", "frontend")), "a kept service is not running")
    expect(before["db"]["health"] == "healthy" and before["redis"]["health"] == "healthy", "DB or Redis is not healthy")
    for name, url in (("api", LOCAL_API), ("proxy", LOCAL_PROXY), ("public", PUBLIC_HEALTH)):
        try:
            expect(ok(url), f"{name} health is not 200 before the change")
        except (OSError, ValueError):
            problems.append(f"{name} health is unreachable before the change")

    facts["credential_hashes"] = fingerprints("formwork-backend-dev")
    facts["runtime_settings_before"] = runtime_settings("formwork-backend-dev")
    facts["backend_env_sha256"] = sha256_file(ROOT / "backend/.env")
    facts["env_differs_only_in_trial_flags"] = env_differs_only_in_trial_flags()
    expect(facts["env_differs_only_in_trial_flags"], "backend/.env.anthropic differs from the pre-release file beyond the two trial flags")

    dumps = sorted((PRIVATE / "backup").glob("formwork_dev_*.sql.gz"))
    archives = sorted((PRIVATE / "backup").glob("formwork_uploads_*.tar.gz"))
    fresh = [p for p in dumps + archives if time.time() - p.stat().st_mtime < 3600 and p.stat().st_size > 1024]
    facts["fresh_backups"] = [p.name for p in fresh]
    if any(p in fresh for p in dumps) and any(p in fresh for p in archives):
        facts["backup_summary"] = dump_summary(dumps[-1])
        facts["live_summary"] = live_summary()
        expect(facts["backup_summary"] == facts["live_summary"], "the fresh dump does not describe the live database")
    else:
        problems.append("no backup of DB and originals from the last hour in the private recovery directory")

    facts["api_requests_last_10_minutes"] = recent_api_requests(10)
    if not arguments.ignore_activity:
        expect(facts["api_requests_last_10_minutes"] == 0, "someone used the API in the last 10 minutes")
    facts["problems"] = problems
    return facts


def avoid_watchdog_window():
    """scripts/ngrok_url_check.sh probes the public URL every quarter hour; keep the blips away from it."""
    position = time.time() % 900
    if not 75 <= position <= 600:
        pause = (900 - position + 75) if position > 600 else (75 - position)
        say(waiting_seconds=round(pause), reason="keep the short API/frontend blips away from the quarter-hour URL probe")
        time.sleep(pause)


def save_private_log(container, name):
    PRIVATE.mkdir(parents=True, exist_ok=True)
    os.chmod(PRIVATE, 0o700)
    raw = subprocess.run(["docker", "logs", container], capture_output=True, text=True)
    target = PRIVATE / name
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as stream:
        stream.write(re.sub(r"(://[^:@\s]+:)[^@\s]+@", r"\1[redacted]@", raw.stdout + raw.stderr))
    return str(target)


def set_trial_flag(mode, report):
    environment = ROOT / "backend/.env.anthropic"
    current, original = environment.read_bytes(), (RELEASE / "previous.env.anthropic").read_bytes()
    assert env_differs_only_in_trial_flags()
    if mode == "keep" or current == original:
        report["trial_flag_change"] = "none"
        return
    # Disabling = removing the two non-secret flag lines, i.e. the exact pre-release file.
    # No extra copy of the credential file is kept; the approved live trial re-adds the two lines.
    descriptor, temporary = tempfile.mkstemp(prefix=".env.anthropic.recovery-", dir=environment.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(original)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, environment)
    finally:
        if os.path.exists(temporary):  # never leave an untracked credential file behind
            os.unlink(temporary)
    assert environment.read_bytes() == original and oct(environment.stat().st_mode & 0o777) == "0o600"
    report["trial_flag_change"] = "pre-release environment restored (live trial disabled)"


def up(name, report):
    process = subprocess.run(DC + ["up", "-d", "--no-deps", "--no-build", name], capture_output=True, text=True, cwd=ROOT)
    with (OUT / ("apply-" + name + ".log")).open("a") as log:
        log.write(f"--- {now()}\n" + process.stdout + process.stderr)
    report["steps"].append({"service": name, "exit_code": process.returncode, "at_utc": now()})
    if process.returncode != 0:
        raise RuntimeError(name + " recreation command failed")


def untouched(expected, report, after):
    """Everything except the service just replaced must still be the same container."""
    actual = identity(expected)
    if actual != expected:
        report["unexpected_change_after_" + after] = {name: actual[name] for name in expected if actual[name] != expected[name]}
        raise RuntimeError("A service that must stay untouched changed during the " + after + " step")


def replace_worker(report):
    keep = identity(("backend", "frontend", "db", "redis", "ngrok"))
    started = time.monotonic()
    try:
        up("celery-worker", report)
        if not wait(lambda: "pong" in command(PING, timeout=15) and service("celery")["image"] == FIXED_ID, 120,
                    give_up=lambda: crashed("celery")):
            raise RuntimeError("worker did not answer on the fixed image")
        report["worker_seconds_to_pong"] = round(time.monotonic() - started, 1)
        time.sleep(20)  # a crash loop shows up as a restart within seconds
        logs = subprocess.run(["docker", "logs", "formwork-celery-dev"], capture_output=True, text=True)
        text = logs.stdout + logs.stderr
        state = service("celery")
        if crashed("celery") or state["restarting"] or " ready." not in text or "Traceback (most recent call last)" in text:
            raise RuntimeError("worker is not stable on the fixed image")
    except Exception:
        report["worker_failure_log"] = save_private_log("formwork-celery-dev", "worker-failure.log")
        # The API was not touched. Point its tag back at the image the running API container uses.
        command(["docker", "tag", UNPATCHED_TAG, "formwork-cad-backend:latest"])
        report["worker_failure_state"] = "API and frontend untouched; worker left as is (it was already down before)"
        raise
    untouched(keep, report, "worker")
    say(service="celery-worker", ready=True, seconds=report["worker_seconds_to_pong"])


def replace_backend(report):
    keep = identity(("celery", "frontend", "db", "redis", "ngrok"))
    started = time.monotonic()
    try:
        up("backend", report)
        ready = lambda: (service("backend")["health"] == "healthy" and service("backend")["image"] == FIXED_ID
                         and ok(LOCAL_API) and ok(LOCAL_PROXY) and ok(PUBLIC_HEALTH))
        if not wait(ready, 150, give_up=lambda: crashed("backend")):
            raise RuntimeError("API did not become healthy on the fixed image")
        if query("SELECT version_num FROM alembic_version") != HEAD:
            raise RuntimeError("migration head changed")
    except Exception:
        report["backend_failure_log"] = save_private_log("formwork-backend-dev", "backend-failure.log")
        try:
            command(["docker", "tag", UNPATCHED_TAG, "formwork-cad-backend:latest"])
            up("backend", report)
            report["backend_rollback_healthy"] = wait(lambda: service("backend")["health"] == "healthy" and ok(LOCAL_PROXY), 150)
        except Exception:
            report["backend_rollback_healthy"] = False
        if not report["backend_rollback_healthy"]:
            report["manual_recovery"] = MANUAL["backend"]
            say(manual_recovery=MANUAL["backend"])
        raise
    report["backend_seconds_to_healthy"] = round(time.monotonic() - started, 1)
    untouched(keep, report, "backend")
    say(service="backend", ready=True, seconds=report["backend_seconds_to_healthy"])


def replace_frontend(report):
    keep = identity(("backend", "celery", "db", "redis", "ngrok"))
    started = time.monotonic()

    def login_ok():
        with urlopen(LOCAL_LOGIN, timeout=5) as response:
            return response.status == 200

    try:
        up("frontend", report)
        ready = lambda: (service("frontend")["image"] == FRONTEND_ID and login_ok() and ok(LOCAL_PROXY) and ok(PUBLIC_HEALTH))
        if not wait(ready, 120, give_up=lambda: crashed("frontend")):
            raise RuntimeError("new frontend did not serve the login page and the API relay")
    except Exception:
        report["frontend_failure_log"] = save_private_log("formwork-frontend-dev", "frontend-failure.log")
        try:
            command(["docker", "tag", OLD_FRONTEND_TAG, "formwork-cad-frontend:latest"])
            up("frontend", report)
            report["frontend_rollback_ok"] = wait(lambda: login_ok() and ok(LOCAL_PROXY), 120)
        except Exception:
            report["frontend_rollback_ok"] = False
        if not report["frontend_rollback_ok"]:
            report["manual_recovery"] = MANUAL["frontend"]
            say(manual_recovery=MANUAL["frontend"])
        raise
    report["frontend_seconds_to_login"] = round(time.monotonic() - started, 1)
    untouched(keep, report, "frontend")
    say(service="frontend", ready=True, seconds=report["frontend_seconds_to_login"])


def apply(report):
    avoid_watchdog_window()
    assert only_live_containers(), "An extra container carries the compose project label; stop before touching anything"
    report["saved_logs"] = [save_private_log("formwork-backend-dev", "backend-before-recovery.log"),
                            save_private_log("formwork-celery-dev", "worker-before-recovery.log")]
    set_trial_flag(report["trial_flag_decision"], report)
    for target in ("formwork-cad-backend:latest", "formwork-cad-celery-worker:latest"):
        command(["docker", "tag", FIXED_TAG, target])
        assert image_id(target) == FIXED_ID
    command(["docker", "tag", FRONTEND_TAG, "formwork-cad-frontend:latest"])
    assert image_id("formwork-cad-frontend:latest") == FRONTEND_ID
    replace_worker(report)
    replace_backend(report)
    replace_frontend(report)


def celery_state():
    """Run inside the API container: the API process environment must reach the worker again,
    and a no-op built-in task must travel publish -> queue -> pool child -> result -> fetch."""
    code = '''import json, time
from src.celery_app import celery_app
from redis import Redis
control = celery_app.control
pong = control.ping(timeout=5)
inspect = control.inspect(timeout=5)
queues = inspect.active_queues() or {}
registered = inspect.registered() or {}
result = {"nodes": len(pong), "pong": bool(pong) and all(v.get("ok") == "pong" for item in pong for v in item.values()),
          "queues": sorted({q["name"] for qs in queues.values() for q in qs}),
          "registered": sorted({t.split(" ")[0] for ts in registered.values() for t in ts})}
started = time.monotonic()
task = celery_app.send_task("celery.backend_cleanup")  # built-in; a no-op for the Redis result backend
task.get(timeout=30)
result["roundtrip_state"] = task.state
result["roundtrip_seconds"] = round(time.monotonic() - started, 2)
task.forget()
client = Redis.from_url(celery_app.conf.broker_url)
result["result_keys_left"] = int(client.exists("celery-task-meta-" + task.id))
for method in ("active", "reserved", "scheduled"):
    rows = getattr(inspect, method)() or {}
    result[method] = sum(len(v) for v in rows.values())
print(json.dumps(result))
'''
    return json.loads(command(["docker", "exec", "-i", "formwork-backend-dev", "python", "-"], input=code).splitlines()[-1])


def postcheck(report, mode):
    before = report["preflight"]["before"]
    after = {name: service(name) for name in SERVICES}
    report["after"] = after
    checks = {}
    checks["schema_unchanged"] = query("SELECT version_num FROM alembic_version") == HEAD
    keep = lambda item: {key: item[key] for key in ("id", "image", "started_at")}
    checks["db_redis_ngrok_unchanged"] = all(keep(before[name]) == keep(after[name]) for name in ("db", "redis", "ngrok"))
    checks["api_and_worker_on_fixed_image"] = all(after[name]["image"] == FIXED_ID for name in ("backend", "celery"))
    checks["frontend_on_verified_image"] = after["frontend"]["image"] == FRONTEND_ID
    checks["no_restart_loops"] = all(after[name]["running"] and not after[name]["restarting"] and after[name]["restart_count"] == 0
                                     for name in ("backend", "celery", "frontend"))
    checks["only_live_containers"] = only_live_containers()
    report["credential_hashes_after"] = {name: fingerprints("formwork-" + name + "-dev") for name in ("backend", "celery")}
    checks["credentials_and_endpoints_unchanged"] = all(item == report["preflight"]["credential_hashes"]
                                                        for item in report["credential_hashes_after"].values())
    report["runtime_settings"] = {name: runtime_settings("formwork-" + name + "-dev") for name in ("backend", "celery")}
    provider = report["preflight"]["runtime_settings_before"]["ai_provider"]
    checks["ai_provider_unchanged"] = all(item["ai_provider"] == provider for item in report["runtime_settings"].values())
    if mode == "keep":
        checks["trial_flags_as_decided"] = all(item["enabled"] is True and item["organization_id"] == ORG
                                               for item in report["runtime_settings"].values())
    else:
        checks["trial_flags_as_decided"] = all(item["enabled"] is False and item["organization_id"] == ""
                                               for item in report["runtime_settings"].values())
    checks["env_differs_only_in_trial_flags"] = env_differs_only_in_trial_flags()
    checks["backend_env_file_unchanged"] = sha256_file(ROOT / "backend/.env") == report["preflight"]["backend_env_sha256"]
    # The running code is the bind-mounted working tree: prove it is still the verified copy
    # and that nothing was edited after the containers loaded it.
    checks["running_source_is_verified_copy"] = source_hashes(FIXED_SOURCE) == source_hashes(ROOT / "backend")
    newest = datetime.datetime.fromtimestamp(newest_source_mtime(ROOT / "backend"), datetime.timezone.utc)
    report["newest_backend_source_mtime_utc"] = newest.isoformat()
    # Docker trims trailing zeros of the fraction, so compare at whole-second precision.
    starts = [datetime.datetime.fromisoformat(after[name]["started_at"][:19] + "+00:00") for name in ("backend", "celery")]
    checks["source_older_than_container_start"] = all(newest < start for start in starts)
    report["health"] = {"backend": http(LOCAL_API), "frontend_proxy": http(LOCAL_PROXY), "public": http(PUBLIC_HEALTH)}
    checks["health_all_200"] = all(item["status"] == 200 for item in report["health"].values())
    report["celery"] = celery_state()
    state = report["celery"]
    checks["api_reaches_worker"] = state["nodes"] == 1 and state["pong"]
    checks["worker_queue_and_tasks"] = state["queues"] == ["celery"] and state["registered"] == sorted(TASKS)
    checks["task_roundtrip"] = state["roundtrip_state"] == "SUCCESS" and state["result_keys_left"] == 0
    report["queue_after"] = queue_state()
    checks["idle_after"] = (state["active"] == state["reserved"] == state["scheduled"] == 0
                            and report["queue_after"]["queued"] == 0 and report["queue_after"]["db_tasks"] == 0)
    logs = {name: subprocess.run(["docker", "logs", "formwork-" + name + "-dev"], capture_output=True, text=True)
            for name in ("backend", "celery")}
    text = {name: item.stdout + item.stderr for name, item in logs.items()}
    report["log_scan"] = {name: {"tracebacks": body.count("Traceback (most recent call last)"),
                                 "version_mismatch": body.count("VersionMismatch")} for name, body in text.items()}
    report["log_scan"]["celery"]["ready"] = " ready." in text["celery"]
    checks["logs_clean"] = (report["log_scan"]["celery"]["ready"]
                            and all(item["tracebacks"] == 0 and item["version_mismatch"] == 0
                                    for item in report["log_scan"].values()))
    report["checks"] = checks
    assert all(checks.values()), "Post-recovery check failed: " + ", ".join(name for name, passed in checks.items() if not passed)


def without_hashes(report):
    """Hashes of credential values are compared in memory only. The written evidence keeps the
    names of the compared settings and the boolean result (added after the 2026-11-10 run, whose
    evidence was sanitized the same way)."""
    note = "compared in memory; not written"
    safe = json.loads(json.dumps(report))
    preflight_facts = safe.get("preflight", {})
    if isinstance(preflight_facts.get("credential_hashes"), dict):
        preflight_facts["credential_hashes"] = {"compared_settings": sorted(preflight_facts["credential_hashes"]), "values": note}
    if "backend_env_sha256" in preflight_facts:
        preflight_facts["backend_env_sha256"] = note
    if isinstance(safe.get("credential_hashes_after"), dict):
        safe["credential_hashes_after"] = {name: {"compared_settings": sorted(item), "values": note}
                                           for name, item in safe["credential_hashes_after"].items()}
    return safe


def main():
    parser = argparse.ArgumentParser()
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--check", action="store_true")
    action.add_argument("--apply", action="store_true")
    parser.add_argument("--trial-flag", choices=("keep", "disable"))
    parser.add_argument("--ignore-activity", action="store_true",
                        help="apply even if the API was used in the last 10 minutes")
    arguments = parser.parse_args()
    assert arguments.check or arguments.trial_flag, "--apply needs the user's decision: --trial-flag keep|disable"
    report = {"started_at_utc": now(), "mode": "check" if arguments.check else "apply",
              "trial_flag_decision": arguments.trial_flag, "steps": [], "order": ["celery-worker", "backend", "frontend"],
              "authorization": "User approved the forward recovery (fixed image for API and worker, then the new frontend) "
                               "with the live-trial flag disabled until the paid AI trial is approved. No AI request is sent."}
    target = OUT / ("recovery-preflight.json" if arguments.check else "recovery-result.json")
    try:
        report["preflight"] = preflight(arguments)
        say(preflight_problems=report["preflight"]["problems"])
        if arguments.apply:
            assert not report["preflight"]["problems"], "Preconditions are not met"
            apply(report)
            postcheck(report, arguments.trial_flag)
        report["exit_code"] = 0 if not report["preflight"]["problems"] else 2
    except Exception as error:
        report["exit_code"] = 1
        report["error"] = f"{type(error).__name__}: {error}"
        raise
    finally:
        report["finished_at_utc"] = now()
        target.write_text(json.dumps(without_hashes(report), ensure_ascii=False, indent=2) + "\n")
    say(exit_code=report["exit_code"], checks=report.get("checks"), result=str(target))
    raise SystemExit(report["exit_code"])


if __name__ == "__main__":
    main()
