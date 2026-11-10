"""Real-data drift measurement on a disposable copy (prefix fwrecov-drift-).

What it measures, on a restored copy of the pre-recovery backup and never on the public stack:
  (A) stored member quantities vs. what the API shows (GET /api/projects/{id}/calculation)
  (B) report exports through HTTP (status / content type / size / magic bytes only)
  (C) what POST /api/projects/{id}/calculation/recalc (HTTP -> Redis -> prefork worker) changes
  (D) the 157-member baseline (tests/golden/baseline_uacj_2f_snapshot.csv) after recalculation

Isolation: --internal network, no published ports, --pull never, unlabeled images
(postgis/postgis:17-3.5, redis:7-alpine, formwork-cad-backend:trial-live-fixed-20261110),
frozen source mounted read-only, uploads = empty tmpfs, synthetic JWT key, AI keys empty,
LOCAL_TRIAL_LIVE_ENABLED=false. Tokens are signed inside the disposable API container and
kept in memory only.

  python3 run_realdata_drift.py up        # network + DB restore + redis + api + worker
  python3 run_realdata_drift.py measure   # (A)-(D), writes the result files
  python3 run_realdata_drift.py control   # same backup recalculated with the committed source (git HEAD)
  python3 run_realdata_drift.py annotate  # export error codes + release-vs-committed summary (no containers)
  python3 run_realdata_drift.py down      # remove everything, verify nothing is left
  python3 run_realdata_drift.py all       # up + measure + down
"""
import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from urllib import request, error
from uuid import uuid4

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
FIXED = Path("/home/syou/backups/formwork-cad/trial-live-20261110-0645/source/backend")
PRIVATE_DIR = Path("/home/syou/backups/formwork-cad/trial-live-recovery-20261110")
DUMP = PRIVATE_DIR / "backup" / "formwork_dev_20261110_173114.sql.gz"
SCRATCH = Path("/tmp/claude-1000/-home-syou/1c1a541b-6762-413b-b035-2c822ee7e6a4/scratchpad")
STATE = SCRATCH / "fwrecov-drift-state.json"
RESULT = OUT / "realdata-drift-result.json"
PRIVATE = PRIVATE_DIR / "realdata-drift-private.json"
IMAGE = "formwork-cad-backend:trial-live-fixed-20261110"
DB_IMAGE = "postgis/postgis:17-3.5"
REDIS_IMAGE = "redis:7-alpine"
DB_NAME = "formwork_drift"
PUBLIC = ["formwork-db-dev", "formwork-redis-dev", "formwork-backend-dev", "formwork-celery-dev",
          "formwork-frontend-dev", "formwork-ngrok-dev"]
BASELINE_PROJECT = "45e3180f-0de0-46a4-9c49-8ee8b5026b5d"
QUANTITY_COLUMNS = ["formwork_area", "formwork_area_sfcgal", "concrete_volume", "effective_area"]


def sh(args, check=True, timeout=300, stdin=None):
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout, input=stdin)
    if check and result.returncode:
        raise RuntimeError(f"command failed ({result.returncode}): {' '.join(args[:7])} ... {result.stderr[-1500:]}")
    return result.stdout.strip()


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def public_state():
    return {name: sh(["docker", "inspect", "-f", "{{.State.StartedAt}} {{.Image}} {{.RestartCount}}", name])
            for name in PUBLIC}


def compose_members():
    return sorted(sh(["docker", "ps", "-a", "--filter", "label=com.docker.compose.project=formwork-cad",
                      "--format", "{{.Names}}"]).split())


def own(prefix="fwrecov-drift-"):
    names = [n for n in sh(["docker", "ps", "-a", "--format", "{{.Names}}"]).splitlines() if n.startswith(prefix)]
    nets = [n for n in sh(["docker", "network", "ls", "--format", "{{.Name}}"]).splitlines() if n.startswith(prefix)]
    return names, nets


def guard_labels(state):
    """After every container start: the compose project must still be exactly the 6 public containers."""
    members = compose_members()
    state.setdefault("label_checks", []).append(members == sorted(PUBLIC))
    if members != sorted(PUBLIC):
        for name in own()[0]:
            subprocess.run(["docker", "rm", "-f", name], capture_output=True)
        raise RuntimeError(f"compose project membership changed: {members}")


def source_hashes(folder):
    paths = [p for name in ("src", "alembic", "scripts", "tests") for p in (folder / name).rglob("*")
             if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"]
    paths += [folder / name for name in ("alembic.ini", "requirements.txt", "entrypoint.sh", "pyproject.toml", "pytest.ini")]
    return {str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(paths)}


def env(state, db=DB_NAME, redis_index=0):
    n = state["names"]
    return [f"DATABASE_URL=postgresql://postgres:synthetic-only@{n['db']}:5432/{db}",
            f"REDIS_URL=redis://{n['redis']}:6379/{redis_index}", "DEBUG=true", "CORS_ORIGINS=http://localhost:3800",
            "JWT_SECRET_KEY=synthetic-realdata-drift-only-not-a-secret", "ACCESS_TOKEN_EXPIRE_MINUTES=180",
            "AI_PROVIDER=anthropic", "ANTHROPIC_API_KEY=", "GEMINI_API_KEY=", "OPENAI_API_KEY=", "SENTRY_DSN=",
            "LOCAL_TRIAL_LIVE_ENABLED=false", "LOCAL_TRIAL_ENV_ORGANIZATION_ID=",
            "PYTHONDONTWRITEBYTECODE=1", "HOME=/tmp"]


def base(state, cpus="1", source=None, db=DB_NAME, redis_index=0):
    args = ["docker", "run", "--pull", "never", "--network", state["network"], "--cpus", cpus,
            "--user", f"{os.getuid()}:{os.getgid()}", "--read-only", "--tmpfs", "/tmp",
            "--mount", f"type=bind,source={source or state['frozen']},target=/app,readonly",
            "--tmpfs", f"/app/uploads:uid={os.getuid()},gid={os.getgid()},mode=700", "-w", "/app"]
    for item in env(state, db, redis_index):
        args += ["-e", item]
    return args


def psql(state, sql, db=DB_NAME):
    return sh(["docker", "exec", "-i", state["names"]["db"], "psql", "-U", "postgres", "-d", db, "-At", "-F", "|",
               "-v", "ON_ERROR_STOP=1", "-f", "-"], stdin=sql, timeout=600)


def psql_json(state, sql, db=DB_NAME):
    text = psql(state, f"SELECT coalesce(json_agg(t), '[]'::json) FROM ({sql}) t", db)
    return json.loads(text)


def save_state(state):
    STATE.write_text(json.dumps(state, indent=1))
    STATE.chmod(0o600)


# --------------------------------------------------------------------------- up
def up():
    assert not STATE.exists(), "state file exists; run down first"
    prefix = "fwrecov-drift-" + uuid4().hex[:8]
    state = dict(prefix=prefix, network=prefix + "-net", started_at_utc=now(),
                 names={key: f"{prefix}-{key}" for key in ("db", "redis", "api", "worker")},
                 public_before=public_state(), image_tag=IMAGE, label_checks=[])
    for tag, key in ((IMAGE, "image_id"), (DB_IMAGE, "db_image_id"), (REDIS_IMAGE, "redis_image_id")):
        state[key] = sh(["docker", "image", "inspect", tag, "--format", "{{.Id}}"])
        labels = json.loads(sh(["docker", "image", "inspect", tag, "--format", "{{json .Config.Labels}}"])) or {}
        assert "com.docker.compose.project" not in labels, f"{tag} carries a compose label"
    state["public_db_image_id"] = sh(["docker", "inspect", "-f", "{{.Image}}", "formwork-db-dev"])
    state["public_db_image_base"] = sh(["docker", "image", "inspect", state["public_db_image_id"], "--format",
                                        '{{index .Config.Labels "com.docker.compose.image"}}'])
    work = SCRATCH / prefix
    frozen = work / "backend"
    work.mkdir(parents=True)
    work.chmod(0o700)
    frozen.mkdir()
    for name in ("src", "alembic", "scripts", "tests"):
        shutil.copytree(FIXED / name, frozen / name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for name in ("alembic.ini", "requirements.txt", "entrypoint.sh", "pyproject.toml", "pytest.ini"):
        shutil.copy2(FIXED / name, frozen / name)
    (frozen / "uploads").mkdir()
    original = source_hashes(FIXED)
    state.update(work=str(work), frozen=str(frozen), source_file_count=len(original),
                 frozen_matches_fixed=original == source_hashes(frozen),
                 fixed_matches_worktree=original == source_hashes(ROOT / "backend"),
                 dump_sha256=hashlib.sha256(DUMP.read_bytes()).hexdigest())
    save_state(state)
    n = state["names"]
    sh(["docker", "network", "create", "--internal", state["network"]])
    state["network_internal"] = sh(["docker", "network", "inspect", state["network"], "--format", "{{.Internal}}"]) == "true"
    assert state["network_internal"]
    sh(["docker", "run", "-d", "--pull", "never", "--name", n["db"], "--network", state["network"], "--cpus", "2",
        "--shm-size", "256m",
        "-e", "POSTGRES_USER=postgres", "-e", "POSTGRES_PASSWORD=synthetic-only", "-e", "POSTGRES_DB=postgres",
        DB_IMAGE])
    guard_labels(state)
    sh(["docker", "run", "-d", "--pull", "never", "--name", n["redis"], "--network", state["network"],
        REDIS_IMAGE, "redis-server", "--save", "", "--appendonly", "no"])
    guard_labels(state)
    save_state(state)
    for _ in range(120):
        ok = subprocess.run(["docker", "exec", n["db"], "psql", "-U", "postgres", "-d", "postgres", "-h", "127.0.0.1",
                             "-c", "select 1"], capture_output=True)
        if ok.returncode == 0:
            break
        time.sleep(1)
    else:
        raise RuntimeError("disposable DB not ready")
    time.sleep(2)
    sh(["docker", "exec", n["db"], "createdb", "-U", "postgres", "-T", "template0", DB_NAME])
    # conftest derives a formwork_test_* database name; an empty one keeps a pytest run away from the copy
    sh(["docker", "exec", n["db"], "createdb", "-U", "postgres", "-T", "template0", "formwork_test_drift"])
    started = time.monotonic()
    unzip = subprocess.Popen(["gzip", "-dc", str(DUMP)], stdout=subprocess.PIPE)
    restore = subprocess.run(["docker", "exec", "-i", n["db"], "psql", "-U", "postgres", "-d", DB_NAME, "-q",
                              "-v", "ON_ERROR_STOP=1"], stdin=unzip.stdout, capture_output=True, timeout=900)
    unzip.stdout.close()
    assert unzip.wait(timeout=60) == 0, "gzip failed"
    state["restore"] = dict(returncode=restore.returncode, seconds=round(time.monotonic() - started, 1),
                            stderr_tail=restore.stderr.decode("utf-8", "replace")[-600:])
    assert restore.returncode == 0, state["restore"]
    state["postgis_isolated"] = psql(state, "SELECT postgis_full_version()")
    state["postgres_isolated"] = psql(state, "SELECT version()")
    # read-only on the public DB: version strings only
    state["postgis_public"] = sh(["docker", "exec", "formwork-db-dev", "psql", "-U", "postgres", "-d", "formwork_dev",
                                  "-Atc", "SELECT postgis_full_version()"])
    state["postgres_public"] = sh(["docker", "exec", "formwork-db-dev", "psql", "-U", "postgres", "-d", "formwork_dev",
                                   "-Atc", "SELECT version()"])
    state["postgis_versions_equal"] = state["postgis_isolated"] == state["postgis_public"]
    state["postgres_versions_equal"] = state["postgres_isolated"] == state["postgres_public"]
    state["alembic_restored"] = psql(state, "select version_num from alembic_version")
    expected = json.loads((OUT / "database-T3.json").read_text())
    counts = {table: int(psql(state, f'select count(*) from "{table}"')) for table in expected}
    state["restored_row_counts_match_public_T3"] = all(counts[t] == expected[t]["count"] for t in expected)
    state["restored_row_count_mismatches"] = {t: [counts[t], expected[t]["count"]] for t in expected
                                              if counts[t] != expected[t]["count"]}
    state["restored_tables"] = len(counts)
    save_state(state)

    sh(base(state) + ["-d", "--name", n["api"], IMAGE, "uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000"])
    guard_labels(state)
    state["api_url"] = wait_health(state)
    state["alembic_after_entrypoint"] = psql(state, "select version_num from alembic_version")
    sh(base(state) + ["-d", "--name", n["worker"], IMAGE,
                      "celery", "-A", "src.celery_app:celery_app", "worker", "--loglevel=info", "--concurrency=2"])
    guard_labels(state)
    for _ in range(120):
        logs = subprocess.run(["docker", "logs", n["worker"]], capture_output=True, text=True)
        if " ready." in logs.stdout + logs.stderr:
            break
        time.sleep(1)
    else:
        raise RuntimeError("worker not ready")
    stats = json.loads(sh(["docker", "exec", n["worker"], "celery", "-A", "src.celery_app:celery_app",
                           "inspect", "stats", "--json"]))
    node = next(iter(stats.values()))
    state["worker_pool"] = {key: node["pool"].get(key) for key in ("implementation", "max-concurrency")}
    state["versions"] = json.loads(sh(["docker", "exec", "-i", n["worker"], "python", "-B", "-"], stdin=(
        "import json\nfrom importlib.metadata import version\n"
        "print(json.dumps({n: version(n) for n in ('celery','kombu','redis','sqlalchemy','fastapi')}))")).splitlines()[-1])
    state["up_finished_at_utc"] = now()
    save_state(state)
    print(json.dumps({k: v for k, v in state.items() if k not in ("public_before",)}, indent=1, ensure_ascii=False))


def wait_health(state, name=None):
    name = name or state["names"]["api"]
    details = json.loads(sh(["docker", "inspect", name]))[0]
    url = "http://" + details["NetworkSettings"]["Networks"][state["network"]]["IPAddress"] + ":8000"
    for _ in range(180):
        try:
            with request.urlopen(url + "/api/health", timeout=2) as response:
                if response.status == 200:
                    return url
        except (OSError, error.URLError):
            pass
        if sh(["docker", "inspect", "-f", "{{.State.Running}}", name]) != "true":
            raise RuntimeError("api exited during startup: " + subprocess.run(
                ["docker", "logs", "--tail", "30", name], capture_output=True, text=True).stderr[-1500:])
        time.sleep(1)
    raise RuntimeError("api not healthy")


# ------------------------------------------------------------------------- down
def down():
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    names, nets = own()
    for name in names:
        assert name.startswith("fwrecov-drift-")
        subprocess.run(["docker", "rm", "-f", "-v", name], capture_output=True, timeout=120)
    for net in nets:
        assert net.startswith("fwrecov-drift-")
        subprocess.run(["docker", "network", "rm", net], capture_output=True, timeout=60)
    if state.get("work"):
        assert Path(state["work"]).name.startswith("fwrecov-drift-") and SCRATCH in Path(state["work"]).parents
        shutil.rmtree(state["work"], ignore_errors=True)
    names, nets = own()
    cleanup = dict(containers_left=names, networks_left=nets,
                   workspace_removed=not (state.get("work") and Path(state["work"]).exists()),
                   compose_project_members=compose_members(),
                   compose_project_is_public_six=compose_members() == sorted(PUBLIC),
                   public_after=public_state(), finished_at_utc=now())
    cleanup["public_unchanged"] = state.get("public_before") == cleanup["public_after"] if state else None
    cleanup["image_tag_still_matches"] = (sh(["docker", "image", "inspect", IMAGE, "--format", "{{.Id}}"])
                                          == state.get("image_id")) if state else None
    if RESULT.exists():
        report = json.loads(RESULT.read_text())
        report["cleanup"] = {k: v for k, v in cleanup.items() if k != "public_after"}
        RESULT.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n")
    STATE.unlink(missing_ok=True)
    print(json.dumps(cleanup, indent=1))
    return cleanup


# ---------------------------------------------------------------------- measure
TOKEN_CODE = r'''
import asyncio, json
from uuid import uuid4
from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from src.config import settings
from src.core.security import create_access_token, get_password_hash
from src.db.models import Organization, User
from src.services.calculation_constants import HYBRID_B_TYPES
ORDER = {"owner": 0, "admin": 1, "member": 2}
async def main():
    engine = create_async_engine(settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://"))
    out = {"b_types": sorted(HYBRID_B_TYPES), "orgs": {}, "live": bool(getattr(settings, "LOCAL_TRIAL_LIVE_ENABLED", False)),
           "ai_keys_empty": not any(getattr(settings, n, None) for n in ("ANTHROPIC_API_KEY", "GEMINI_API_KEY", "OPENAI_API_KEY"))}
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        for org in (await db.scalars(select(Organization))).all():
            users = [u for u in (await db.scalars(select(User).where(
                User.organization_id == org.id, User.is_active))).all() if u.role in ORDER]
            users.sort(key=lambda u: ORDER[u.role])
            if not users:
                # the copy only: an organization without any user cannot be reached through HTTP at all
                user = User(id=uuid4(), organization_id=org.id, email=f"synthetic-{uuid4().hex[:8]}@example.invalid",
                            hashed_password=get_password_hash("synthetic-drift-only"), role="owner", is_active=True)
                db.add(user)
                await db.commit()
            else:
                user = users[0]
            out["orgs"][str(org.id)] = {"role": user.role, "actor_id": str(user.id),
                "synthetic_user": user.email.startswith("synthetic-") and user.email.endswith("@example.invalid"),
                "token": create_access_token(user.id, org.id, user.role)}
    await engine.dispose()
    print(json.dumps(out))
asyncio.run(main())
'''

BASELINE_CODE = r'''
import asyncio, json, sys
from pathlib import Path
from uuid import UUID
sys.path.insert(0, "/app")
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from src.config import settings
from scripts.quantity_diff import diff_snapshots
from scripts.quantity_snapshot import fetch_quantities, write_csv, total_adopted_area
BASE = Path("/app/tests/golden/baseline_uacj_2f_snapshot.csv")
async def main():
    engine = create_async_engine(settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://"))
    async with async_sessionmaker(engine)() as db:
        rows = await fetch_quantities(db, UUID("%s"))
        await db.rollback()
    await engine.dispose()
    current, stripped = Path("/tmp/drift-current.csv"), Path("/tmp/drift-baseline.csv")
    write_csv(rows, current)
    with BASE.open("r", encoding="utf-8-sig", newline="") as fp:
        body = [line for line in fp if not line.lstrip().startswith("#")]
    with stripped.open("w", encoding="utf-8-sig", newline="") as fp:
        fp.writelines(body)
    r = diff_snapshots(stripped, current)
    print(json.dumps({"current_members": len(rows), "current_total_adopted": total_adopted_area(rows),
        "has_diff": r.has_diff, "removed": len(r.removed), "added": len(r.added), "changed": len(r.changed),
        "total_before": r.total_before, "total_after": r.total_after,
        "changes": [{"member_id": c.member_id, "fields": [{"column": f.column, "before": f.before, "after": f.after,
                     "delta": f.delta} for f in c.changes]} for c in r.changed]}))
asyncio.run(main())
''' % BASELINE_PROJECT

EXPORTS = [("excel", "export/excel", b"PK\x03\x04"), ("pdf", "export/pdf", b"%PDF"), ("csv", "export/csv", None),
           ("internal_breakdown_xlsx", "export/internal-breakdown", b"PK\x03\x04"),
           ("audit_report_pdf", "export/audit-report", b"%PDF"),
           ("mlit_summary_xlsx", "export/mlit/summary", b"PK\x03\x04"),
           ("mlit_detail_xlsx", "export/mlit/detail", b"PK\x03\x04"),
           ("mlit_floor_xlsx", "export/mlit/floor", b"PK\x03\x04"),
           ("internal_breakdown_rows_json", "export/internal-breakdown/rows", None),
           ("calculation_report_json", "export/calculation-report", None)]
REASONS = [("原図との対応根拠が未解決です", "evidence_unresolved_self"),
           ("同じ階の部材に原図との対応が未解決", "evidence_unresolved_same_floor"),
           ("保存された数量がありません", "stored_area_missing"),
           ("保存された体積がありません", "stored_volume_missing"),
           ("保存された面積が不正です", "stored_area_invalid"),
           ("保存された体積が不正です", "stored_volume_invalid")]
NEW_RULE = {"evidence_unresolved_self", "evidence_unresolved_same_floor", "stored_volume_missing"}
SNAPSHOT_SQL = """
select m.id::text id, f.project_id::text project_id, m.floor_id::text floor_id, m.type, m.name,
       m.formwork_area, m.formwork_area_sfcgal, m.concrete_volume, m.effective_area, m.solid_volume,
       coalesce(m.is_locked,false) is_locked, coalesce(m.is_locked_by_approval,false) frozen,
       coalesce(m.is_deleted,false) is_deleted, coalesce(m.needs_review,false) needs_review,
       coalesce(m.is_confirmed,false) is_confirmed, md5(coalesce(m.review_reason,'')) review_md5
from members m join floors f on f.id = m.floor_id
"""


def num(value):
    return float(value) if isinstance(value, str) else value


def jis(value, digits):
    from decimal import ROUND_HALF_UP, Decimal
    if value is None:
        return None
    if value != value or value in (float("inf"), float("-inf")):
        return value
    return float(Decimal(str(round(float(value), 12))).quantize(Decimal(10) ** -digits, rounding=ROUND_HALF_UP))


def adopted(row, b_types):
    if row["is_locked"]:
        return row["formwork_area"]
    if row["type"] in b_types and row["formwork_area_sfcgal"] is not None:
        return row["formwork_area_sfcgal"]
    return row["formwork_area"]


def snapshot(state, db=DB_NAME):
    rows = psql_json(state, SNAPSHOT_SQL, db)
    for row in rows:
        for column in QUANTITY_COLUMNS + ["solid_volume"]:
            row[column] = num(row[column])
    return {row["id"]: row for row in rows}


def table_counts(state):
    tables = ("members", "calculation_reasons", "calculation_histories", "snapshots", "background_tasks", "users")
    return {t: int(psql(state, f"select count(*) from {t}")) for t in tables}


def stored_summary(rows, b_types):
    live = [r for r in rows if not r["is_deleted"]]
    out = dict(member_count=len(live), deleted_count=len(rows) - len(live),
               locked=sum(r["is_locked"] for r in live), approval_frozen=sum(r["frozen"] for r in live),
               needs_review=sum(r["needs_review"] for r in live),
               not_confirmed=sum(not r["is_confirmed"] for r in live), columns={})
    for column in QUANTITY_COLUMNS:
        values = [r[column] for r in live]
        out["columns"][column] = dict(null=sum(v is None for v in values), zero=sum(v == 0 for v in values),
                                      sum_raw=round(sum(v for v in values if v is not None), 6))
    areas = [adopted(r, b_types) for r in live]
    out["adopted_area_null"] = sum(a is None for a in areas)
    out["adopted_area_sum_rounded_per_member"] = round(sum(jis(a, 2) for a in areas if a is not None), 2)
    out["concrete_volume_sum_rounded_per_member"] = round(
        sum(jis(r["concrete_volume"], 3) for r in live if r["concrete_volume"] is not None), 3)
    return out


def classify(detail):
    cats = []
    for message in detail.get("calculation_errors") or []:
        for prefix, name in REASONS:
            if message.startswith(prefix):
                cats.append(name)
                break
        else:
            cats.append("dimensions_missing" if detail.get("missing_fields") and "寸法" in message
                        else "calculation_error_other")
    return sorted(set(cats))


def scalars(obj):
    if isinstance(obj, dict):
        return {k: scalars(v) for k, v in obj.items() if not isinstance(v, (list, str)) or k in ("status", "review_state")}
    return obj


class Client:
    def __init__(self, url, token):
        self.url, self.token = url, token

    def call(self, method, path, timeout=180):
        req = request.Request(self.url + path, method=method, data=b"{}" if method == "POST" else None,
                              headers={"Cookie": "access_token=" + self.token, "Content-Type": "application/json"})
        started = time.monotonic()
        try:
            with request.urlopen(req, timeout=timeout) as response:
                status, headers, body = response.status, response.headers, response.read()
        except error.HTTPError as exc:
            status, headers, body = exc.code, exc.headers, exc.read()
        except Exception as exc:  # noqa: BLE001 - a transport failure is a finding, not a crash
            return 0, {}, f"{type(exc).__name__}: {exc}".encode(), round(time.monotonic() - started, 2)
        return status, headers, body, round(time.monotonic() - started, 2)


def api_view(client, pid, rows, b_types, private):
    status, _, body, seconds = client.call("GET", f"/api/projects/{pid}/calculation?mode=standard")
    out = dict(http_status=status, seconds=seconds)
    if status != 200:
        private["calculation_error"] = body[:800].decode("utf-8", "replace")
        return out, {}
    data = json.loads(body)
    details = {d["id"]: d for d in data["details"]}
    reasons, hidden, sources = {}, {}, {}
    new_only_count, new_only_area, old_rule_count = 0, 0.0, 0
    per_member = {}
    for mid, d in details.items():
        cats = classify(d) if d["calculation_status"] == "excluded" else []
        per_member[mid] = dict(status=d["calculation_status"], source=d["area_source"], cats=cats,
                               area=d["formwork_area"], volume=d["concrete_volume"],
                               unconfirmed=bool(d["input_status"]["confirmation_required"]) and not d["input_status"]["is_confirmed"],
                               blocking=bool(d["input_status"].get("quantity_blocking")))
        sources[d["area_source"]] = sources.get(d["area_source"], 0) + 1
        stored_area = jis(adopted(rows[mid], b_types), 2) if mid in rows else None
        for cat in cats:
            reasons[cat] = reasons.get(cat, 0) + 1
            hidden[cat] = round(hidden.get(cat, 0.0) + (stored_area or 0.0), 2)
        if cats and set(cats) <= NEW_RULE:
            new_only_count += 1
            new_only_area += stored_area or 0.0
        elif cats:
            old_rule_count += 1
        if cats:
            private.setdefault("excluded_messages", {})[mid] = d["calculation_errors"]
    out.update(total_formwork_area=data["total_formwork_area"], total_concrete_volume=data["total_concrete_volume"],
               completion=scalars(data["completion"]), detail_count=len(details),
               calculated=sum(d["calculation_status"] == "calculated" for d in details.values()),
               excluded=sum(d["calculation_status"] == "excluded" for d in details.values()),
               input_unconfirmed=sum(m["unconfirmed"] for m in per_member.values()),
               quantity_blocking_members=sum(m["blocking"] for m in per_member.values()),
               area_source_counts=sources, excluded_reason_counts=reasons,
               stored_adopted_area_hidden_by_reason=hidden,
               excluded_only_by_new_rules=dict(count=new_only_count, stored_adopted_area=round(new_only_area, 2)),
               excluded_with_preexisting_reason=old_rule_count)
    private["completion_full"] = data["completion"]
    return out, per_member


def error_code(parsed):
    """ASCII error code only (the message can carry member labels and stays in the private file)."""
    if not isinstance(parsed, dict):
        return None
    inner = parsed.get("error") if isinstance(parsed.get("error"), dict) else parsed
    for key in ("code", "error_code"):
        if isinstance(inner.get(key), str) and inner[key].isascii():
            return inner[key]
    return None


def exports(client, pid, private):
    out = {}
    for key, path, magic in EXPORTS:
        status, headers, body, seconds = client.call("GET", f"/api/projects/{pid}/{path}")
        kind = headers.get("Content-Type", "") if headers else ""
        item = dict(http_status=status, content_type=kind, size=len(body), seconds=seconds,
                    first_bytes_hex=body[:4].hex(), first_bytes_ascii=body[:4].decode("ascii") if status == 200 and body[:4].isascii() else None,
                    stale_headers=sorted(k.lower() for k in headers.keys() if k.lower().startswith("x-calculation")) if headers else [])
        if status == 200:
            item["magic_ok"] = (body[:4] == magic) if magic else None
            if key == "csv":
                item["line_count"] = body.count(b"\n")
        else:
            try:
                parsed = json.loads(body)
            except ValueError:
                parsed = {"raw": body[:300].decode("utf-8", "replace")}
            item["error_keys"] = sorted(parsed) if isinstance(parsed, dict) else None
            item["error_code"] = error_code(parsed)
            private.setdefault("export_errors", {})[key] = parsed
        out[key] = item
    return out


def recalc(client, pid, deadline, private):
    if time.monotonic() > deadline:
        return dict(submitted=False, reason="time_budget_exhausted")
    status, _, body, _ = client.call("POST", f"/api/projects/{pid}/calculation/recalc")
    try:
        accepted = json.loads(body)
    except ValueError:
        accepted = {"raw": body[:300].decode("utf-8", "replace")}
    out = dict(submitted=True, post_status=status)
    if status != 202:
        private["recalc_rejection"] = accepted
        out["rejection_keys"] = sorted(accepted) if isinstance(accepted, dict) else None
        return out
    out["task_id"] = accepted.get("task_id")
    started, task = time.monotonic(), {}
    while time.monotonic() - started < 2100:
        code, _, body, _ = client.call("GET", f"/api/spatial-calc/tasks/{accepted['task_id']}", timeout=30)
        task = json.loads(body) if code == 200 else {"status": f"HTTP {code}"}
        if str(task.get("status", "")).upper().endswith(("COMPLETED", "FAILED", "CANCELLED")):
            break
        time.sleep(2)
    result = task.get("result") or {}
    out.update(seconds=round(time.monotonic() - started, 1), final_status=str(task.get("status")),
               progress=result.get("progress") if isinstance(result, dict) else None,
               has_error=bool(task.get("error")))
    private["recalc_task"] = dict(result=result, error=task.get("error"))
    return out


def bucket(delta):
    size = abs(delta)
    for limit, name in ((1e-9, "lt_1e-9"), (0.005, "lt_0.005"), (0.05, "lt_0.05"), (0.5, "lt_0.5"), (5, "lt_5")):
        if size < limit:
            return name
    return "ge_5"


def transition(before, after):
    if before is None and after is None:
        return "null_unchanged"
    if before is None:
        return "null_to_value"
    if after is None:
        return "value_to_null"
    return "unchanged" if before == after else "changed"


def drift(pre_rows, post_rows, pre_api, post_api, b_types):
    """Member-by-member comparison of the stored quantity columns before / after the HTTP recalculation."""
    columns = {c: {} for c in QUANTITY_COLUMNS + ["adopted_area", "adopted_area_rounded_2dp", "concrete_volume_rounded_3dp"]}
    buckets = {c: {} for c in columns}
    by_type, records = {}, []
    explained = {}
    ids = sorted(set(pre_rows) | set(post_rows))
    out = dict(members_only_before=sum(i not in post_rows for i in ids), members_only_after=sum(i not in pre_rows for i in ids))
    for mid in ids:
        if mid not in pre_rows or mid not in post_rows:
            continue
        b, a = pre_rows[mid], post_rows[mid]
        if b["is_deleted"] and a["is_deleted"]:
            continue
        values = {c: (b[c], a[c]) for c in QUANTITY_COLUMNS}
        values["adopted_area"] = (adopted(b, b_types), adopted(a, b_types))
        values["adopted_area_rounded_2dp"] = tuple(jis(v, 2) for v in values["adopted_area"])
        values["concrete_volume_rounded_3dp"] = (jis(b["concrete_volume"], 3), jis(a["concrete_volume"], 3))
        for column, (before, after) in values.items():
            kind = transition(before, after)
            columns[column][kind] = columns[column].get(kind, 0) + 1
            if kind == "changed":
                name = bucket(after - before)
                buckets[column][name] = buckets[column].get(name, 0) + 1
                if after == 0:
                    columns[column]["changed_to_zero"] = columns[column].get("changed_to_zero", 0) + 1
                if before == 0:
                    columns[column]["changed_from_zero"] = columns[column].get("changed_from_zero", 0) + 1
        before, after = values["adopted_area_rounded_2dp"]
        vb, va = values["concrete_volume_rounded_3dp"]
        kind = transition(before, after)
        vkind = transition(vb, va)
        slot = by_type.setdefault(b["type"], {})
        slot["area_" + kind] = slot.get("area_" + kind, 0) + 1
        slot["volume_" + vkind] = slot.get("volume_" + vkind, 0) + 1
        moved = kind not in ("unchanged", "null_unchanged") or vkind not in ("unchanged", "null_unchanged")
        if moved:
            post_cats = (post_api.get(mid) or {}).get("cats", [])
            pre_cats = (pre_api.get(mid) or {}).get("cats", [])
            if b["is_locked"] or b["frozen"]:
                why = "LOCKED_OR_FROZEN_MEMBER_MOVED"
            elif "value_to_null" in (kind, vkind) and set(post_cats) & {"evidence_unresolved_self", "evidence_unresolved_same_floor"}:
                why = "held_null_input_evidence_unresolved"
            elif "value_to_null" in (kind, vkind):
                why = "VALUE_TO_NULL_WITHOUT_EVIDENCE_REASON"
            elif post_cats:
                why = "excluded_after:" + "+".join(post_cats)
            elif pre_cats:
                why = "was_excluded_before:" + "+".join(pre_cats)
            else:
                why = "value_changed_no_api_reason"
            explained[why] = explained.get(why, 0) + 1
            records.append(dict(member_id=mid, type=b["type"], area_before=before, area_after=after,
                                area_delta=None if None in (before, after) else round(after - before, 2),
                                volume_before=vb, volume_after=va,
                                volume_delta=None if None in (vb, va) else round(va - vb, 3),
                                locked=b["is_locked"], approval_frozen=b["frozen"], classification=why,
                                api_status_before=(pre_api.get(mid) or {}).get("status"),
                                api_status_after=(post_api.get(mid) or {}).get("status")))
    records.sort(key=lambda r: -max(abs(r["area_delta"] if r["area_delta"] is not None else (r["area_before"] or r["area_after"] or 0)),
                                    abs(r["volume_delta"] if r["volume_delta"] is not None else (r["volume_before"] or r["volume_after"] or 0))))
    locked_moved = sum(r["locked"] or r["approval_frozen"] for r in records)
    out.update(columns=columns, changed_abs_delta_buckets=buckets, by_member_type=by_type,
               members_with_adopted_area_or_volume_moved=len(records), moved_classification=explained,
               locked_or_frozen_members_moved=locked_moved,
               needs_review_flipped=sum(pre_rows[i]["needs_review"] != post_rows[i]["needs_review"]
                                        for i in ids if i in pre_rows and i in post_rows),
               review_reason_changed=sum(pre_rows[i]["review_md5"] != post_rows[i]["review_md5"]
                                         for i in ids if i in pre_rows and i in post_rows))
    return out, records


def baseline_check(state):
    text = sh(["docker", "exec", "-i", state["names"]["api"], "python", "-B", "-"], stdin=BASELINE_CODE, timeout=180)
    return json.loads(text.splitlines()[-1])


def baseline_pytest(state, recalc_mode):
    """The repository test itself, pointed at the disposable copy only."""
    name = state["prefix"] + "-pytest"
    subprocess.run(["docker", "rm", "-f", name], capture_output=True)
    args = base(state) + ["--name", name, "-e", "PYTHONPATH=/app"]
    if recalc_mode:
        args += ["-e", "FORMWORK_BASELINE_RECALC=1"]
    args += ["--entrypoint", "python", IMAGE, "-B", "-m", "pytest", "tests/test_baseline_snapshot.py", "-q",
             "-p", "no:cacheprovider", "--no-header", "-x", "--tb=short"]
    started = time.monotonic()
    proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    time.sleep(1.5)
    guard_labels(state)
    try:
        output = proc.communicate(timeout=900)[0]
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)
    tail = [line for line in output.splitlines() if line.strip()][-1] if output.strip() else ""
    return dict(mode="recalc" if recalc_mode else "stored", returncode=proc.returncode, summary_line=tail[:200],
                seconds=round(time.monotonic() - started, 1)), output


def write_outputs(report, private):
    RESULT.write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str) + "\n")
    fd = os.open(PRIVATE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as stream:
        json.dump(private, stream, ensure_ascii=False, indent=1, default=str)
    os.chmod(PRIVATE, 0o600)


def measure():
    state = json.loads(STATE.read_text())
    budget = int(os.environ.get("RECALC_BUDGET_SECONDS", "900"))
    auth = json.loads(sh(["docker", "exec", "-i", state["names"]["api"], "python", "-B", "-"], stdin=TOKEN_CODE).splitlines()[-1])
    b_types = set(auth["b_types"])
    tokens = {org: item.pop("token") for org, item in auth["orgs"].items()}  # memory only
    projects = psql_json(state, "select p.id::text id, p.organization_id::text organization_id, p.name, "
                                "p.settings->>'status' approval_status, p.quantity_basis, "
                                "p.calculation_stale_at is not null stale, p.calculation_stale_reason, "
                                "(select count(*) from floors f where f.project_id = p.id) floors from projects p order by p.created_at")
    history = psql_json(state, "select distinct on (project_id) project_id::text project_id, created_at, total_formwork_area, "
                               "total_concrete_volume from calculation_histories order by project_id, created_at desc")
    history = {h["project_id"]: h for h in history}
    report = dict(status="running", started_at_utc=now(), prefix=state["prefix"],
                  environment={k: state.get(k) for k in (
                      "image_tag", "image_id", "db_image_id", "redis_image_id", "public_db_image_id", "public_db_image_base",
                      "network_internal", "postgis_versions_equal", "postgres_versions_equal", "postgis_isolated",
                      "alembic_restored", "alembic_after_entrypoint", "restored_row_counts_match_public_T3",
                      "restored_tables", "dump_sha256", "frozen_matches_fixed", "fixed_matches_worktree",
                      "source_file_count", "worker_pool", "versions", "restore")},
                  safety=dict(local_trial_live_enabled=auth["live"], ai_keys_empty=auth["ai_keys_empty"],
                              uploads="empty tmpfs", published_ports=False, real_provider_requests=0,
                              public_database_writes=0, public_api_write_requests=0),
                  hybrid_b_types=sorted(b_types),
                  auth={org: item for org, item in auth["orgs"].items()},
                  table_counts={"before": table_counts(state)}, projects={})
    private = dict(note="names and messages; do not copy into the repository", projects={})
    clients = {org: Client(state["api_url"], token) for org, token in tokens.items()}

    resume = Path(state["work"]) / "resume.pickle"
    if os.environ.get("RESUME") == "1":
        import pickle
        report, private, pre_rows, pre_api, by_project = pickle.loads(resume.read_bytes())
        return finish(state, report, private, pre_rows, pre_api, by_project, projects, clients, b_types)
    pre_rows = snapshot(state)
    by_project = {}
    for row in pre_rows.values():
        by_project.setdefault(row["project_id"], {})[row["id"]] = row
    pre_api = {}
    for p in projects:
        pid, org = p["id"], p["organization_id"]
        rows = by_project.get(pid, {})
        entry = report["projects"][pid] = dict(
            organization_id=org, approval_status=p["approval_status"], quantity_basis=p["quantity_basis"],
            stale_flag=p["stale"], floors=p["floors"], api_reachable=org in clients,
            organization_has_real_user=bool(org in auth["orgs"] and not auth["orgs"][org]["synthetic_user"]),
            last_recorded_history=({k: v for k, v in history[pid].items() if k != "project_id"} if pid in history else None),
            before=dict(stored=stored_summary(list(rows.values()), b_types)))
        secret = private["projects"][pid] = dict(name=p["name"], stale_reason=p["calculation_stale_reason"], before={}, after={})
        if org in clients:
            entry["before"]["api"], pre_api[pid] = api_view(clients[org], pid, rows, b_types, secret["before"])
            entry["before"]["exports"] = exports(clients[org], pid, secret["before"])
            api = entry["before"]["api"]
            if api.get("http_status") == 200:
                stored = entry["before"]["stored"]["adopted_area_sum_rounded_per_member"]
                entry["before"]["display_vs_stored"] = dict(
                    stored_adopted_area=stored, api_total_formwork_area=api["total_formwork_area"],
                    area_difference=round(api["total_formwork_area"] - stored, 2),
                    stored_concrete_volume=entry["before"]["stored"]["concrete_volume_sum_rounded_per_member"],
                    api_total_concrete_volume=api["total_concrete_volume"],
                    volume_difference=round(api["total_concrete_volume"] - entry["before"]["stored"]["concrete_volume_sum_rounded_per_member"], 3),
                    differs=abs(api["total_formwork_area"] - stored) > 0.005 or abs(
                        api["total_concrete_volume"] - entry["before"]["stored"]["concrete_volume_sum_rounded_per_member"]) > 0.0005)
    report["baseline"] = dict(project_id=BASELINE_PROJECT, stored_before_recalc=baseline_check(state))
    report["phase"] = "before-recalc measured"
    write_outputs(report, private)
    print("pre done", now(), flush=True)
    if os.environ.get("STOP_AFTER_PRE") == "1":
        return

    # customer-reachable organizations first, then the baseline, then the rest by size
    def order(p):
        real = report["projects"][p["id"]]["organization_has_real_user"]
        return (0 if real else 1 if p["id"] == BASELINE_PROJECT else 2, len(by_project.get(p["id"], {})))
    deadline = time.monotonic() + budget
    queue = [p for p in sorted(projects, key=order) if p["organization_id"] in clients]

    def run(p):
        result = recalc(clients[p["organization_id"]], p["id"], deadline, private["projects"][p["id"]])
        print("recalc", p["id"], result.get("final_status") or result.get("reason") or result.get("post_status"),
              result.get("seconds"), flush=True)
        return p["id"], result
    with ThreadPoolExecutor(max_workers=2) as pool:
        for pid, result in pool.map(run, queue):
            report["projects"][pid]["recalc"] = result
    for p in projects:
        report["projects"][p["id"]].setdefault("recalc", dict(submitted=False, reason="no organization: not reachable through HTTP"))
    report["phase"] = "recalc finished"
    write_outputs(report, private)
    import pickle
    resume.write_bytes(pickle.dumps((report, private, pre_rows, pre_api, by_project)))
    resume.chmod(0o600)
    finish(state, report, private, pre_rows, pre_api, by_project, projects, clients, b_types)


def finish(state, report, private, pre_rows, pre_api, by_project, projects, clients, b_types):
    post_rows = snapshot(state)
    post_by_project = {}
    for row in post_rows.values():
        post_by_project.setdefault(row["project_id"], {})[row["id"]] = row
    all_records = []
    for p in projects:
        pid, org = p["id"], p["organization_id"]
        entry, secret = report["projects"][pid], private["projects"][pid]
        rows = post_by_project.get(pid, {})
        entry["after"] = dict(stored=stored_summary(list(rows.values()), b_types))
        post_api = {}
        if org in clients:
            entry["after"]["api"], post_api = api_view(clients[org], pid, rows, b_types, secret["after"])
            entry["after"]["exports"] = exports(clients[org], pid, secret["after"])
            api = entry["after"]["api"]
            if api.get("http_status") == 200:
                stored = entry["after"]["stored"]["adopted_area_sum_rounded_per_member"]
                volume = entry["after"]["stored"]["concrete_volume_sum_rounded_per_member"]
                entry["after"]["display_vs_stored"] = dict(
                    stored_adopted_area=stored, api_total_formwork_area=api["total_formwork_area"],
                    area_difference=round(api["total_formwork_area"] - stored, 2),
                    stored_concrete_volume=volume, api_total_concrete_volume=api["total_concrete_volume"],
                    volume_difference=round(api["total_concrete_volume"] - volume, 3),
                    differs=abs(api["total_formwork_area"] - stored) > 0.005 or abs(api["total_concrete_volume"] - volume) > 0.0005)
                before = entry["before"].get("api", {})
                if before.get("http_status") == 200:
                    entry["display_change"] = dict(
                        total_formwork_area=[before["total_formwork_area"], api["total_formwork_area"]],
                        total_concrete_volume=[before["total_concrete_volume"], api["total_concrete_volume"]],
                        calculated=[before["calculated"], api["calculated"]], excluded=[before["excluded"], api["excluded"]],
                        completion_status=[before["completion"].get("status"), api["completion"].get("status")])
        entry["drift"], records = drift(by_project.get(pid, {}), rows, pre_api.get(pid, {}), post_api, b_types)
        entry["drift"]["top_moved_members"] = records[:15]
        names = {r["id"]: r["name"] for r in rows.values()}
        secret["moved_members"] = [dict(r, name=names.get(r["member_id"])) for r in records]
        for record in records:
            all_records.append(dict(record, project_id=pid))
    report["table_counts"]["after"] = table_counts(state)
    report["baseline"]["stored_after_http_recalc"] = baseline_check(state)
    report["phase"] = "after-recalc measured"
    write_outputs(report, private)
    print("post done", now(), flush=True)

    if os.environ.get("SKIP_PYTEST") != "1":
        report["baseline"]["pytest_stored_mode_after_http_recalc"], output = baseline_pytest(state, False)
        private["baseline_pytest_stored_output"] = output[-6000:]
        report["baseline"]["pytest_recalc_mode"], output = baseline_pytest(state, True)
        private["baseline_pytest_recalc_output"] = output[-6000:]
        final_rows = snapshot(state)
        base_before = {i: r for i, r in post_rows.items() if r["project_id"] == BASELINE_PROJECT}
        base_after = {i: r for i, r in final_rows.items() if r["project_id"] == BASELINE_PROJECT}
        compare, _ = drift(base_before, base_after, {}, {}, b_types)
        report["baseline"]["direct_recalc_vs_http_recalc"] = dict(
            adopted_area=compare["columns"]["adopted_area"], concrete_volume=compare["columns"]["concrete_volume"])
        other_before = {i: r for i, r in post_rows.items() if r["project_id"] != BASELINE_PROJECT}
        other_after = {i: r for i, r in final_rows.items() if r["project_id"] != BASELINE_PROJECT}
        report["baseline"]["pytest_touched_other_projects"] = any(
            other_before[i][c] != other_after[i][c] for i in other_before for c in QUANTITY_COLUMNS)

    # ---- totals
    entries = report["projects"]
    measured = [e for e in entries.values() if e["recalc"].get("final_status", "").upper().endswith("COMPLETED")]

    def total(column, kind):
        return sum(e["drift"]["columns"][column].get(kind, 0) for e in measured)
    all_records.sort(key=lambda r: -max(abs(r["area_delta"] if r["area_delta"] is not None else (r["area_before"] or r["area_after"] or 0)),
                                        abs(r["volume_delta"] if r["volume_delta"] is not None else (r["volume_before"] or r["volume_after"] or 0))))
    classification = {}
    for e in measured:
        for key, value in e["drift"]["moved_classification"].items():
            classification[key] = classification.get(key, 0) + value
    export_rows = [(pid, phase, key, item) for pid, e in entries.items() for phase in ("before", "after")
                   for key, item in (e.get(phase, {}).get("exports") or {}).items()]
    report["totals"] = dict(
        projects_total=len(entries),
        projects_api_reachable=sum(e["api_reachable"] for e in entries.values()),
        projects_in_organizations_with_real_users=sum(e["organization_has_real_user"] for e in entries.values()),
        projects_display_differs_from_stored_before=sorted(
            pid for pid, e in entries.items() if e["before"].get("display_vs_stored", {}).get("differs")),
        projects_display_differs_from_stored_after=sorted(
            pid for pid, e in entries.items() if e.get("after", {}).get("display_vs_stored", {}).get("differs")),
        projects_recalc_completed=len(measured),
        projects_recalc_not_completed=sorted(pid for pid, e in entries.items() if e not in measured),
        projects_recalc_changed=sorted(pid for pid, e in entries.items()
                                       if e in measured and e["drift"]["members_with_adopted_area_or_volume_moved"]),
        members_compared=sum(sum(v for k, v in e["drift"]["columns"]["adopted_area_rounded_2dp"].items()
                                 if not k.startswith("changed_")) for e in measured),
        adopted_area_rounded={k: total("adopted_area_rounded_2dp", k) for k in
                              ("unchanged", "changed", "value_to_null", "null_to_value", "null_unchanged")},
        concrete_volume_rounded={k: total("concrete_volume_rounded_3dp", k) for k in
                                 ("unchanged", "changed", "value_to_null", "null_to_value", "null_unchanged")},
        members_changed_by_recalc=sum(e["drift"]["members_with_adopted_area_or_volume_moved"] for e in measured),
        members_became_null_by_recalc=sum(
            1 for r in all_records if (r["area_before"] is not None and r["area_after"] is None)
            or (r["volume_before"] is not None and r["volume_after"] is None)),
        locked_or_frozen_members_moved=sum(e["drift"]["locked_or_frozen_members_moved"] for e in measured),
        moved_classification=classification,
        top_moved_members=all_records[:40],
        exports_checked=len(export_rows),
        exports_failed=sum(1 for _, _, _, item in export_rows
                           if item["http_status"] != 200 or item.get("magic_ok") is False),
        exports_non_200=[dict(project_id=pid, phase=phase, export=key, http_status=item["http_status"],
                              error_code=item.get("error_code")) for pid, phase, key, item in export_rows
                         if item["http_status"] != 200],
        export_status_counts={phase: {str(code): sum(1 for _, ph, _, item in export_rows
                                                     if ph == phase and item["http_status"] == code)
                                      for code in sorted({item["http_status"] for _, _, _, item in export_rows})}
                              for phase in ("before", "after")})
    # ---- log evidence of the disposable worker / api
    for key in ("api", "worker"):
        logs = subprocess.run(["docker", "logs", state["names"][key]], capture_output=True, text=True)
        text = logs.stdout + logs.stderr
        info = json.loads(sh(["docker", "inspect", state["names"][key]]))[0]
        report.setdefault("containers", {})[key] = dict(
            running=info["State"]["Running"], restart_count=info["RestartCount"], oom_killed=info["State"]["OOMKilled"],
            tracebacks=text.count("Traceback (most recent call last)"),
            tasks_received=text.count("] received"), tasks_succeeded=text.count("] succeeded in"),
            tasks_raised=text.count("] raised"), external_hosts_mentioned=sorted(
                h for h in ("api.anthropic.com", "generativelanguage.googleapis.com", "api.openai.com") if h in text))
        private.setdefault("container_log_tail", {})[key] = text[-4000:]
    report.update(status="complete", phase="complete", finished_at_utc=now())
    write_outputs(report, private)
    print(json.dumps({k: v for k, v in report["totals"].items() if k not in ("top_moved_members",)}, indent=1))
    print(json.dumps(report["baseline"], indent=1)[:3000])


# ---------------------------------------------------------------------- control
HEAD_DB = "formwork_drift_head"


def control():
    """Same backup, same image, same PostGIS - but the committed source (git HEAD) instead of the released
    working tree. Separates "what the release changed" from "what any recalculation of old stored values changes".
    HEAD is the last commit; whether exactly this code ran before the release is not provable (bind mount)."""
    state = json.loads(STATE.read_text())
    report = json.loads(RESULT.read_text())
    private = json.loads(PRIVATE.read_text())
    n = state["names"]
    head = Path(state["work"]) / "head"
    names = {key: f"{state['prefix']}-{key}-head" for key in ("api", "worker")}
    out = report["control_head"] = dict(started_at_utc=now(), commit=sh(["git", "-C", str(ROOT), "rev-parse", "HEAD"]),
                                        image_tag=IMAGE, entrypoint_bypassed=True, projects={})
    secret = private["control_head"] = dict(projects={})
    try:
        if not head.exists():
            head.mkdir()
            archive = subprocess.Popen(["git", "-C", str(ROOT), "archive", "HEAD", "backend/src", "backend/scripts",
                                        "backend/alembic", "backend/alembic.ini", "backend/pyproject.toml"],
                                       stdout=subprocess.PIPE)
            subprocess.run(["tar", "-x", "-C", str(head), "--strip-components=1"], stdin=archive.stdout, check=True)
            assert archive.wait(timeout=60) == 0
            (head / "uploads").mkdir()
        out["source_file_count"] = sum(1 for p in (head / "src").rglob("*.py"))
        changed = [f for f in ("src/services/estimation_service.py", "src/services/calculation_service.py",
                               "src/services/quantity_read_service.py", "src/services/spatial_calculation_service_v2.py",
                               "src/db/queries/spatial_queries.py", "src/services/calculation_constants.py")
                   if (head / f).read_bytes() != (Path(state["frozen"]) / f).read_bytes()]
        out["calculation_files_differing_from_release"] = changed
        if HEAD_DB not in psql(state, "select datname from pg_database", "postgres").split():
            sh(["docker", "exec", n["db"], "createdb", "-U", "postgres", "-T", "template0", HEAD_DB])
            unzip = subprocess.Popen(["gzip", "-dc", str(DUMP)], stdout=subprocess.PIPE)
            restore = subprocess.run(["docker", "exec", "-i", n["db"], "psql", "-U", "postgres", "-d", HEAD_DB, "-q",
                                      "-v", "ON_ERROR_STOP=1"], stdin=unzip.stdout, capture_output=True, timeout=900)
            assert unzip.wait(timeout=60) == 0 and restore.returncode == 0, restore.stderr[-500:]
            psql(state, "ANALYZE", HEAD_DB)
        for name in names.values():
            subprocess.run(["docker", "rm", "-f", name], capture_output=True)
        common = dict(source=str(head), db=HEAD_DB, redis_index=1)
        # the committed source has an older migration head than the restored schema: no entrypoint, no alembic
        sh(base(state, **common) + ["-d", "--name", names["api"], "--entrypoint", "uvicorn", IMAGE,
                                    "src.main:app", "--host", "0.0.0.0", "--port", "8000"])
        guard_labels(state)
        sh(base(state, **common) + ["-d", "--name", names["worker"], "--entrypoint", "celery", IMAGE,
                                    "-A", "src.celery_app:celery_app", "worker", "--loglevel=info", "--concurrency=2"])
        guard_labels(state)
        url = wait_health(state, names["api"])
        for _ in range(120):
            logs = subprocess.run(["docker", "logs", names["worker"]], capture_output=True, text=True)
            if " ready." in logs.stdout + logs.stderr:
                break
            time.sleep(1)
        else:
            raise RuntimeError("head worker not ready")
        auth = json.loads(sh(["docker", "exec", "-i", names["api"], "python", "-B", "-"], stdin=TOKEN_CODE).splitlines()[-1])
        b_types = set(auth["b_types"])
        out["hybrid_b_types_equal_to_release"] = sorted(b_types) == report["hybrid_b_types"]
        clients = {org: Client(url, item["token"]) for org, item in auth["orgs"].items()}
        pre = snapshot(state, HEAD_DB)
        by_project = {}
        for row in pre.values():
            by_project.setdefault(row["project_id"], {})[row["id"]] = row
        wanted = [pid for pid, e in report["projects"].items()
                  if e["api_reachable"] and (e["organization_has_real_user"] or pid == BASELINE_PROJECT)]
        wanted.sort(key=lambda pid: len(by_project.get(pid, {})))
        # (1) what the committed code displays for the untouched stored values
        for pid, e in report["projects"].items():
            if not e["api_reachable"]:
                continue
            client = clients[e["organization_id"]]
            status, _, body, _ = client.call("GET", f"/api/projects/{pid}/calculation?mode=standard")
            item = out["projects"][pid] = dict(display_http_status=status)
            if status == 200:
                data = json.loads(body)
                item.update(display_total_formwork_area=data["total_formwork_area"],
                            display_total_concrete_volume=data["total_concrete_volume"],
                            display_calculated=sum(d.get("calculation_status") == "calculated" for d in data["details"]),
                            display_excluded=sum(d.get("calculation_status") == "excluded" for d in data["details"]),
                            release_display_total_formwork_area=e["before"]["api"].get("total_formwork_area"),
                            release_display_total_concrete_volume=e["before"]["api"].get("total_concrete_volume"))
                item["display_equal_to_release"] = (
                    item["display_total_formwork_area"] == item["release_display_total_formwork_area"]
                    and item["display_total_concrete_volume"] == item["release_display_total_concrete_volume"])
        RESULT.write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str) + "\n")
        # (2) recalculation with the committed code, member by member against the release recalculation
        deadline = time.monotonic() + int(os.environ.get("RECALC_BUDGET_SECONDS", "480"))

        def run(pid):
            holder = secret["projects"].setdefault(pid, {})
            result = recalc(clients[report["projects"][pid]["organization_id"]], pid, deadline, holder)
            print("head recalc", pid, result.get("final_status") or result.get("reason") or result.get("post_status"),
                  result.get("seconds"), flush=True)
            return pid, result
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = dict(pool.map(run, wanted))
        post_head = snapshot(state, HEAD_DB)
        post_release = snapshot(state)
        for pid, result in results.items():
            item = out["projects"][pid]
            item["recalc"] = result
            if not str(result.get("final_status", "")).upper().endswith("COMPLETED"):
                continue
            ids = [i for i, r in post_head.items() if r["project_id"] == pid and not r["is_deleted"]]
            compare = {}
            for column in QUANTITY_COLUMNS:
                kinds = {}
                for i in ids:
                    kind = transition(post_head[i][column], post_release[i][column])
                    kinds[kind] = kinds.get(kind, 0) + 1
                compare[column] = kinds
            areas = [(jis(adopted(post_head[i], b_types), 2), jis(adopted(post_release[i], b_types), 2)) for i in ids]
            volumes = [(jis(post_head[i]["concrete_volume"], 3), jis(post_release[i]["concrete_volume"], 3)) for i in ids]
            item["committed_code_vs_release_after_recalc"] = dict(
                members=len(ids), columns=compare,
                adopted_area_identical=sum(a == b for a, b in areas),
                adopted_area_value_in_committed_null_in_release=sum(a is not None and b is None for a, b in areas),
                adopted_area_both_values_differ=sum(None not in (a, b) and a != b for a, b in areas),
                concrete_volume_identical=sum(a == b for a, b in volumes),
                adopted_area_total_committed=round(sum(a for a, _ in areas if a is not None), 2),
                adopted_area_total_release=round(sum(b for _, b in areas if b is not None), 2),
                concrete_volume_total_committed=round(sum(a for a, _ in volumes if a is not None), 3),
                concrete_volume_total_release=round(sum(b for _, b in volumes if b is not None), 3),
                adopted_area_total_stored_before=report["projects"][pid]["before"]["stored"]["adopted_area_sum_rounded_per_member"])
            status, _, body, _ = clients[report["projects"][pid]["organization_id"]].call(
                "GET", f"/api/projects/{pid}/calculation?mode=standard")
            if status == 200:
                data = json.loads(body)
                item["display_after_recalc"] = dict(
                    total_formwork_area=data["total_formwork_area"], total_concrete_volume=data["total_concrete_volume"],
                    excluded=sum(d.get("calculation_status") == "excluded" for d in data["details"]),
                    release_total_formwork_area=report["projects"][pid]["after"]["api"].get("total_formwork_area"),
                    release_excluded=report["projects"][pid]["after"]["api"].get("excluded"))
        for key, name in names.items():
            logs = subprocess.run(["docker", "logs", name], capture_output=True, text=True)
            text = logs.stdout + logs.stderr
            out.setdefault("containers", {})[key] = dict(tracebacks=text.count("Traceback (most recent call last)"),
                                                         tasks_succeeded=text.count("] succeeded in"),
                                                         tasks_raised=text.count("] raised"))
        out["status"] = "complete"
    except BaseException as exc:
        out["status"] = "failed"
        out["error"] = f"{type(exc).__name__}: {str(exc)[:600]}"
        raise
    finally:
        for name in names.values():
            subprocess.run(["docker", "rm", "-f", name], capture_output=True)
        out["finished_at_utc"] = now()
        write_outputs(report, private)
    print(json.dumps(out, indent=1)[:6000])


def annotate():
    """Fill the ASCII export error codes from the private file (the first measurement only looked at the top
    level of the error body) and add the release-vs-committed summary. No container is needed."""
    report = json.loads(RESULT.read_text())
    private = json.loads(PRIVATE.read_text())
    for pid, entry in report["projects"].items():
        for phase in ("before", "after"):
            errors = private["projects"][pid].get(phase, {}).get("export_errors") or {}
            for key, item in (entry.get(phase, {}).get("exports") or {}).items():
                if item["http_status"] != 200:
                    item["error_code"] = error_code(errors.get(key))
                if item.get("first_bytes_ascii") and not item["first_bytes_ascii"].isascii():
                    item["first_bytes_ascii"] = None  # CSV starts with a non-ASCII header label
    rows = [(pid, phase, key, item) for pid, e in report["projects"].items() for phase in ("before", "after")
            for key, item in (e.get(phase, {}).get("exports") or {}).items()]
    totals = report["totals"]
    totals["exports_non_200"] = [dict(project_id=pid, phase=phase, export=key, http_status=item["http_status"],
                                      error_code=item.get("error_code")) for pid, phase, key, item in rows
                                 if item["http_status"] != 200]
    totals["exports_non_200_by_code"] = {}
    for row in totals["exports_non_200"]:
        key = f"{row['http_status']} {row['error_code']}"
        totals["exports_non_200_by_code"][key] = totals["exports_non_200_by_code"].get(key, 0) + 1
    totals["exports_magic_mismatch"] = sum(1 for _, _, _, item in rows if item.get("magic_ok") is False)
    totals["exports_http_5xx_or_transport_error"] = sum(1 for _, _, _, item in rows
                                                         if item["http_status"] >= 500 or item["http_status"] == 0)
    control = report.get("control_head", {}).get("projects", {})
    if control:
        both = {pid: c["committed_code_vs_release_after_recalc"] for pid, c in control.items()
                if "committed_code_vs_release_after_recalc" in c}
        totals["control_committed_source"] = dict(
            commit=report["control_head"]["commit"],
            display_compared_projects=sum("display_equal_to_release" in c for c in control.values()),
            display_differs_projects=sorted(pid for pid, c in control.items() if c.get("display_equal_to_release") is False),
            recalc_compared_projects=len(both),
            recalc_compared_members=sum(v["members"] for v in both.values()),
            recalc_identical_members=sum(v["adopted_area_identical"] for v in both.values()),
            recalc_value_in_committed_null_in_release=sum(v["adopted_area_value_in_committed_null_in_release"] for v in both.values()),
            recalc_both_values_differ=sum(v["adopted_area_both_values_differ"] for v in both.values()),
            recalc_volume_identical_members=sum(v["concrete_volume_identical"] for v in both.values()),
            recalc_differs_projects=sorted(pid for pid, v in both.items() if v["adopted_area_identical"] != v["members"]))
    totals["release_only_effect_members"] = dict(
        newly_excluded_from_display_before_recalc=sum(
            e["before"].get("api", {}).get("excluded_only_by_new_rules", {}).get("count", 0) for e in report["projects"].values()),
        stored_adopted_area_hidden_before_recalc=round(sum(
            e["before"].get("api", {}).get("excluded_only_by_new_rules", {}).get("stored_adopted_area", 0.0)
            for e in report["projects"].values()), 2),
        set_to_null_by_recalc=totals["members_became_null_by_recalc"])
    report["annotated_at_utc"] = now()
    write_outputs(report, private)
    print(json.dumps({k: v for k, v in totals.items() if k not in ("top_moved_members", "exports_non_200")}, indent=1))


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command == "up":
        try:
            up()
        except BaseException:
            down()
            raise
    elif command == "down":
        down()
    elif command == "measure":
        measure()
    elif command == "control":
        control()
    elif command == "annotate":
        annotate()
    elif command == "all":
        try:
            up()
            measure()
            control()
            annotate()
        finally:
            down()
    else:
        raise SystemExit(__doc__)
