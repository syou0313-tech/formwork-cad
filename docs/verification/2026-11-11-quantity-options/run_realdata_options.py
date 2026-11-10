#!/usr/bin/env python3
"""数量の選択肢（2026-11-11）: 実案件の複製での再計算と、非公開の手計算との部材別の照合。

  python3 run_realdata_options.py up <commit>     # 隔離の網・DB の復元（11-10 17:31 の退避）・redis・API・処理担当
  python3 run_realdata_options.py run <variant>   # 設定を HTTP で書き、案件を HTTP → 処理担当で再計算し、
                                                  # 部材の数量を非公開の場所に保存
  python3 run_realdata_options.py compare         # 非公開の手計算と部材別に照合（詳細は非公開、リポジトリには件数と合計）
  python3 run_realdata_options.py down            # 片付け（fwqo-real- で始まるものだけ）

variant（積算の設定）:
  default       設定を書かない（既定＝ラーメン構造・東西が先・柱を通す・別の階も判定）。6 案件
  ns_first      壁・床板の 3 案件を「南北方向の部材を先に計る」
  beam_through  基礎の 2 案件を「基礎梁を通す」（11-10 までの製品の扱い）
  wall          柱の無い 462a2e57 を「壁式構造」

守ること: 公開中のスタック（formwork-*-dev）には触れない。網は --internal でポートを公開しない。
イメージは compose のラベルの無いもの（postgis/postgis:17-3.5・redis:7-alpine・
formwork-cad-backend:constraints-check-20261110＝公開中と同じ pip freeze）。ソースは指定の commit を
git archive で凍結して読み取り専用でマウントする。AI のキーは空。トークンは使い捨ての API コンテナの中で
合成の鍵で署名し、このプロセスのメモリにだけ置く。部材別の値は顧客のデータなので非公開の場所
（PRIVATE、権限 700）にだけ書き、リポジトリの結果（RESULT）には件数・合計・時間だけを書く。
"""
import datetime
from decimal import ROUND_HALF_UP, Decimal
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from urllib import error, request

HERE = Path(__file__).resolve().parent
WORKTREE = HERE.parents[2]
DUMP = Path("/home/syou/backups/formwork-cad/trial-live-recovery-20261110/backup/formwork_dev_20261110_173114.sql.gz")
HANDCALC = Path("/home/syou/backups/formwork-cad/trial-live-recovery-20261110")
PRIVATE = Path("/home/syou/backups/formwork-cad/quantity-options-20261111")
SCRATCH = Path(os.environ.get("FWQO_REAL_SCRATCH")
               or "/tmp/claude-1000/-home-syou/1c1a541b-6762-413b-b035-2c822ee7e6a4/scratchpad/fwqo-real")
STATE = SCRATCH / "state.json"
RESULT = HERE / "realdata-options-result.json"
IMAGE = "formwork-cad-backend:constraints-check-20261110"
DB_IMAGE = "postgis/postgis:17-3.5"
REDIS_IMAGE = "redis:7-alpine"
PREFIX = "fwqo-real-"
NET = PREFIX + "net"
N = {k: PREFIX + k for k in ("db", "redis", "api", "worker")}
DB_NAME = "formwork_dev"
PUBLIC = sorted(["formwork-db-dev", "formwork-redis-dev", "formwork-backend-dev", "formwork-celery-dev",
                 "formwork-frontend-dev", "formwork-ngrok-dev"])
P = {
    "462a2e57": "462a2e57-3bba-4295-b062-b3ea33d8a704",
    "a356218a": "a356218a-fb96-4756-ba98-56b1f1d59db7",
    "675d1261": "675d1261-7313-4b33-a869-74ed746645b4",
    "b4491018": "b4491018-5fdc-4ed7-add4-9b1338304e4b",
    "3fdb2949": "3fdb2949-ceb8-4c6c-a1c6-2f4dd3ff6920",
    "45e3180f": "45e3180f-0de0-46a4-9c49-8ee8b5026b5d",
}
# 処理時間の測定だけに使う検証用の案件（2026-08-01 に作られた多階のベンチ。手計算の照合はしない）
TIMING = {
    "cd781ad8": "cd781ad8-2f53-4851-a705-6d21e7081b7b",  # _検証_ベンチ段階2-4_5F（785 部材・5 階）
    "1b833a18": "1b833a18-f503-47e8-a084-25c287e804d6",  # _検証_ベンチ段階2-4_3F（471 部材・3 階）
}
ALL = {**P, **TIMING}
OPTION_KEYS = ("structure_type", "same_type_order", "foundation_beam_column", "cross_floor_contacts")
VARIANTS = {
    "default": {short: None for short in P},  # None = 設定を書かない
    "ns_first": {s: {"same_type_order": "ns_first"} for s in ("462a2e57", "a356218a", "3fdb2949")},
    "beam_through": {s: {"foundation_beam_column": "beam_through"} for s in ("675d1261", "b4491018")},
    "wall": {"462a2e57": {"structure_type": "wall"}},
    "timing": {short: None for short in TIMING},
}
SNAPSHOT_SQL = """
select coalesce(json_agg(t), '[]'::json) from (
select m.id::text id, f.project_id::text project_id, f.name floor_name, m.type, m.name,
       m.formwork_area, m.formwork_area_sfcgal, m.concrete_volume,
       coalesce(m.is_locked,false) is_locked, coalesce(m.is_deleted,false) is_deleted,
       m.bottom_face_policy
from members m join floors f on f.id = m.floor_id
where f.project_id::text in ({ids}) and not coalesce(m.is_deleted,false)) t
"""


def sh(args, check=True, timeout=300, stdin=None):
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout, input=stdin)
    if check and result.returncode:
        raise RuntimeError(f"command failed ({result.returncode}): {' '.join(args[:8])} ... {result.stderr[-1500:]}")
    return result.stdout.strip()


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def public_state():
    return {n: sh(["docker", "inspect", "-f", "{{.State.StartedAt}} {{.Image}} {{.RestartCount}}", n]) for n in PUBLIC}


def compose_members():
    return sorted(sh(["docker", "ps", "-a", "--filter", "label=com.docker.compose.project=formwork-cad",
                      "--format", "{{.Names}}"]).split())


def guard():
    """compose の公開の 6 つに、隔離のコンテナが混ざっていないこと（ラベルの取り違えの検出）"""
    members = compose_members()
    if members != PUBLIC:
        for name in N.values():
            subprocess.run(["docker", "rm", "-f", name], capture_output=True)
        raise RuntimeError(f"compose project membership changed: {members}")
    return True


def psql(sql, timeout=600):
    return sh(["docker", "exec", "-i", N["db"], "psql", "-X", "-q", "-U", "postgres", "-d", DB_NAME, "-At",
               "-v", "ON_ERROR_STOP=1", "-f", "-"], stdin=sql, timeout=timeout)


def write_private(path, data):
    PRIVATE.mkdir(mode=0o700, exist_ok=True)
    PRIVATE.chmod(0o700)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    path.chmod(0o600)


def load_state():
    return json.loads(STATE.read_text())


def save_state(state):
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1))
    STATE.chmod(0o600)


def source_digest(folder):
    paths = sorted(p for p in folder.rglob("*") if p.is_file() and "__pycache__" not in p.parts)
    digest = hashlib.sha256()
    for p in paths:
        digest.update(str(p.relative_to(folder)).encode() + b"\0" + hashlib.sha256(p.read_bytes()).digest())
    return digest.hexdigest(), len(paths)


def base(cpus):
    args = ["docker", "run", "--pull", "never", "--network", NET, "--cpus", cpus,
            "--user", f"{os.getuid()}:{os.getgid()}", "--read-only", "--tmpfs", "/tmp",
            "--mount", f"type=bind,source={SCRATCH / 'src' / 'backend'},target=/app,readonly",
            "--tmpfs", f"/app/uploads:uid={os.getuid()},gid={os.getgid()},mode=700", "-w", "/app"]
    for item in [f"DATABASE_URL=postgresql://postgres:synthetic-only@{N['db']}:5432/{DB_NAME}",
                 f"REDIS_URL=redis://{N['redis']}:6379/0", "DEBUG=true", "CORS_ORIGINS=http://localhost:3800",
                 "JWT_SECRET_KEY=synthetic-qo-real-only-not-a-secret", "ACCESS_TOKEN_EXPIRE_MINUTES=600",
                 "AI_PROVIDER=anthropic", "ANTHROPIC_API_KEY=", "GEMINI_API_KEY=", "OPENAI_API_KEY=", "SENTRY_DSN=",
                 "LOCAL_TRIAL_LIVE_ENABLED=false", "LOCAL_TRIAL_ENV_ORGANIZATION_ID=",
                 "PYTHONDONTWRITEBYTECODE=1", "HOME=/tmp"]:
        args += ["-e", item]
    return args


def wait_health():
    details = json.loads(sh(["docker", "inspect", N["api"]]))[0]
    url = "http://" + details["NetworkSettings"]["Networks"][NET]["IPAddress"] + ":8000"
    for _ in range(240):
        try:
            with request.urlopen(url + "/api/health", timeout=2) as response:
                if response.status == 200:
                    return url
        except (OSError, error.URLError):
            pass
        if sh(["docker", "inspect", "-f", "{{.State.Running}}", N["api"]]) != "true":
            raise RuntimeError("api exited: " + subprocess.run(["docker", "logs", "--tail", "30", N["api"]],
                                                              capture_output=True, text=True).stderr[-1500:])
        time.sleep(1)
    raise RuntimeError("api not healthy")


def up(commit):
    assert not STATE.exists(), f"already set up ({STATE})"
    existing = sh(["docker", "ps", "-a", "--format", "{{.Names}}"]).splitlines()
    assert not [n for n in existing if n.startswith(PREFIX)], "fwqo-real- containers already exist"
    assert not [n for n in sh(["docker", "network", "ls", "--format", "{{.Name}}"]).splitlines()
                if n.startswith(PREFIX)], "fwqo-real- network already exists"
    SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)
    full = sh(["git", "-C", str(WORKTREE), "rev-parse", f"{commit}^{{commit}}"])
    state = dict(started_at_utc=now(), commit=full, public_before=public_state(), label_checks=[], image_ids={})
    for tag in (IMAGE, DB_IMAGE, REDIS_IMAGE):
        labels = json.loads(sh(["docker", "image", "inspect", tag, "--format", "{{json .Config}}"])).get("Labels") or {}
        assert "com.docker.compose.project" not in labels, f"{tag} carries a compose label"
        state["image_ids"][tag] = sh(["docker", "image", "inspect", tag, "--format", "{{.Id}}"])
    public_ids = {sh(["docker", "inspect", "-f", "{{.Image}}", n]) for n in PUBLIC}
    assert not ({state["image_ids"][DB_IMAGE], state["image_ids"][REDIS_IMAGE]} & public_ids), "public image reused"
    src = SCRATCH / "src"
    if src.exists():
        shutil.rmtree(src)
    src.mkdir(mode=0o700)
    archive = subprocess.run(["git", "-C", str(WORKTREE), "archive", full, "backend"], capture_output=True, check=True)
    subprocess.run(["tar", "-x", "-C", str(src)], input=archive.stdout, check=True)
    (src / "backend" / "uploads").mkdir(exist_ok=True)
    state["source_digest"], state["source_files"] = source_digest(src / "backend")
    state["backend_tree"] = sh(["git", "-C", str(WORKTREE), "rev-parse", f"{full}:backend"])
    state["dump_sha256"] = hashlib.sha256(DUMP.read_bytes()).hexdigest()
    save_state(state)

    sh(["docker", "network", "create", "--internal", NET])
    assert sh(["docker", "network", "inspect", NET, "--format", "{{.Internal}}"]) == "true"
    sh(["docker", "run", "-d", "--pull", "never", "--name", N["db"], "--network", NET, "--cpus", "3", "--shm-size", "256m",
        "-e", "POSTGRES_USER=postgres", "-e", "POSTGRES_PASSWORD=synthetic-only", "-e", "POSTGRES_DB=postgres", DB_IMAGE])
    state["label_checks"].append(guard())
    sh(["docker", "run", "-d", "--pull", "never", "--name", N["redis"], "--network", NET,
        REDIS_IMAGE, "redis-server", "--save", "", "--appendonly", "no"])
    state["label_checks"].append(guard())
    for _ in range(120):
        if subprocess.run(["docker", "exec", N["db"], "psql", "-U", "postgres", "-d", "postgres", "-h", "127.0.0.1",
                           "-c", "select 1"], capture_output=True).returncode == 0:
            break
        time.sleep(1)
    else:
        raise RuntimeError("DB not ready")
    time.sleep(2)
    sh(["docker", "exec", N["db"], "createdb", "-U", "postgres", "-T", "template0", DB_NAME])
    started = time.monotonic()
    unzip = subprocess.Popen(["gzip", "-dc", str(DUMP)], stdout=subprocess.PIPE)
    restore = subprocess.run(["docker", "exec", "-i", N["db"], "psql", "-X", "-U", "postgres", "-d", DB_NAME, "-q",
                              "-v", "ON_ERROR_STOP=1"], stdin=unzip.stdout, capture_output=True, timeout=900)
    unzip.stdout.close()
    assert unzip.wait(timeout=60) == 0
    state["restore"] = dict(returncode=restore.returncode, seconds=round(time.monotonic() - started, 1))
    assert restore.returncode == 0, restore.stderr.decode("utf-8", "replace")[-800:]
    state["postgis"] = psql("SELECT postgis_full_version()")[:200]
    state["alembic_restored"] = psql("select version_num from alembic_version")
    state["member_counts"] = dict(line.split("|") for line in psql(
        "select f.project_id::text || '|' || count(*) from members m join floors f on f.id = m.floor_id "
        "where not coalesce(m.is_deleted,false) group by f.project_id").splitlines())
    state["settings_before"] = {short: psql(f"select coalesce(settings::text,'null') from projects where id = '{pid}'")
                                for short, pid in P.items()}
    save_state(state)

    sh(base("2") + ["-d", "--name", N["api"], IMAGE, "uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000"],
       timeout=120)
    state["label_checks"].append(guard())
    state["api_url"] = wait_health()
    state["alembic_after_entrypoint"] = psql("select version_num from alembic_version")
    sh(base("3") + ["-d", "--name", N["worker"], IMAGE,
                    "celery", "-A", "src.celery_app:celery_app", "worker", "--loglevel=info", "--concurrency=2"])
    state["label_checks"].append(guard())
    for _ in range(180):
        logs = subprocess.run(["docker", "logs", N["worker"]], capture_output=True, text=True)
        if " ready." in logs.stdout + logs.stderr:
            break
        time.sleep(1)
    else:
        raise RuntimeError("worker not ready")
    state["ports"] = {name: sh(["docker", "inspect", "-f", "{{json .HostConfig.PortBindings}}", name])
                      for name in N.values()}
    state["up_finished_at_utc"] = now()
    save_state(state)
    print(json.dumps({k: v for k, v in state.items() if k not in ("public_before",)}, ensure_ascii=False, indent=1))


TOKEN_CODE = r'''
import asyncio, json
from uuid import uuid4, UUID
from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from src.config import settings
from src.core.security import create_access_token, get_password_hash
from src.db.models import Organization, User, Project
from src.services.calculation_constants import HYBRID_B_TYPES
ORDER = {"owner": 0, "admin": 1, "member": 2}
async def main(pids):
    engine = create_async_engine(settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://"))
    out = {"b_types": sorted(HYBRID_B_TYPES), "orgs": {}, "project_org": {},
           "live": bool(getattr(settings, "LOCAL_TRIAL_LIVE_ENABLED", False)),
           "ai_keys_empty": not any(getattr(settings, n, None) for n in ("ANTHROPIC_API_KEY", "GEMINI_API_KEY", "OPENAI_API_KEY"))}
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        for pid in pids:
            project = await db.get(Project, UUID(pid))
            out["project_org"][pid] = str(project.organization_id) if project and project.organization_id else None
        for org_id in sorted({v for v in out["project_org"].values() if v}):
            org = await db.get(Organization, UUID(org_id))
            users = [u for u in (await db.scalars(select(User).where(
                User.organization_id == org.id, User.is_active))).all() if u.role in ORDER]
            users.sort(key=lambda u: ORDER[u.role])
            if not users:
                user = User(id=uuid4(), organization_id=org.id, email=f"synthetic-{uuid4().hex[:8]}@example.invalid",
                            hashed_password=get_password_hash("synthetic-qo-only"), role="owner", is_active=True)
                db.add(user)
                await db.commit()
            else:
                user = users[0]
            out["orgs"][org_id] = {"role": user.role,
                "synthetic_user": user.email.startswith("synthetic-") and user.email.endswith("@example.invalid"),
                "token": create_access_token(user.id, org.id, user.role)}
    await engine.dispose()
    print(json.dumps(out))
asyncio.run(main(PROJECT_IDS))
'''


def call(url, token, method, path, body=None, timeout=180):
    data = None
    if method in ("POST", "PUT"):
        data = json.dumps(body if body is not None else {}).encode()
    req = request.Request(url + path, method=method, data=data,
                          headers={"Cookie": "access_token=" + token, "Content-Type": "application/json"})
    try:
        with request.urlopen(req, timeout=timeout) as response:
            return response.status, response.read()
    except error.HTTPError as exc:
        return exc.code, exc.read()
    except Exception as exc:  # noqa: BLE001
        return 0, f"{type(exc).__name__}: {exc}".encode()


def jis(value, digits=2):
    if value is None:
        return None
    return Decimal(str(round(float(value), 12))).quantize(Decimal(10) ** -digits, rounding=ROUND_HALF_UP)


def adopted(row, b_types):
    """画面・帳票が採用する値（run_realdata_drift.py と同じ: ロックは人の値、B の型は幾何 B、ほかは A）"""
    if row["is_locked"]:
        return row["formwork_area"]
    if row["type"] in b_types and row["formwork_area_sfcgal"] is not None:
        return row["formwork_area_sfcgal"]
    return row["formwork_area"]


def run(variant):
    assert variant in VARIANTS, variant
    state = load_state()
    guard()
    targets = VARIANTS[variant]
    pids = [ALL[s] for s in targets]
    code = TOKEN_CODE.replace("PROJECT_IDS", json.dumps(list(ALL.values())))
    auth = json.loads(sh(["docker", "exec", "-i", N["api"], "python", "-B", "-"], stdin=code).splitlines()[-1])
    tokens = {org: item.pop("token") for org, item in auth["orgs"].items()}  # メモリにだけ置く
    assert auth["ai_keys_empty"] and not auth["live"], auth
    url = state["api_url"]
    record = dict(variant=variant, started_at_utc=now(), auth=auth, projects={})

    for short, options in targets.items():
        pid = ALL[short]
        token = tokens[auth["project_org"][pid]]
        item = record["projects"].setdefault(short, {"members": int(state["member_counts"].get(pid, 0))})
        if options is not None:
            payload = {key: options.get(key) for key in OPTION_KEYS}  # 書かないキーは null（既定に戻す）
            status, body = call(url, token, "PUT", f"/api/projects/{pid}", {"settings": payload})
            item["put_settings"] = dict(status=status, payload=payload)
            assert status == 200, body[:400]
        status, body = call(url, token, "GET", f"/api/projects/{pid}/readiness", timeout=120)
        readiness = json.loads(body) if status == 200 else {}
        items = {i.get("key"): i for i in readiness.get("items", [])} if isinstance(readiness, dict) else {}
        item["readiness_status"] = status
        item["calculation_settings"] = (items.get("calculation_settings") or {}).get("settings")
        item["base_slab_candidates"] = (items.get("base_slab_candidates") or {}).get("count")
        item["floors_share_elevation"] = (items.get("floors_share_elevation") or {}).get("count")
        item["_base_slab_members"] = [dict(id=m.get("id"), reasons=m.get("reasons"))
                                      for m in (items.get("base_slab_candidates") or {}).get("members", [])]

    def recalc(short):
        pid = ALL[short]
        token = tokens[auth["project_org"][pid]]
        item = record["projects"][short]
        status, body = call(url, token, "POST", f"/api/projects/{pid}/calculation/recalc")
        item["post_status"] = status
        if status != 202:
            item["rejection"] = body[:400].decode("utf-8", "replace")
            return
        accepted = json.loads(body)
        started, task = time.monotonic(), {}
        while time.monotonic() - started < 2400:
            code_, body = call(url, token, "GET", f"/api/spatial-calc/tasks/{accepted['task_id']}", timeout=30)
            task = json.loads(body) if code_ == 200 else {"status": f"HTTP {code_}"}
            if str(task.get("status", "")).upper().endswith(("COMPLETED", "FAILED", "CANCELLED")):
                break
            time.sleep(2)
        item.update(task_id=accepted.get("task_id"), seconds=round(time.monotonic() - started, 1),
                    final_status=str(task.get("status")), has_error=bool(task.get("error")),
                    error=str(task.get("error"))[:400] if task.get("error") else None)
        print(variant, "recalc", short, item["members"], item["final_status"], item["seconds"], flush=True)

    # 1 件ずつ（処理時間を他の案件の負荷と混ぜずに測るため。大きい案件から）
    for short in sorted(targets, key=lambda s: -int(state["member_counts"].get(ALL[s], 0))):
        recalc(short)

    rows = json.loads(psql(SNAPSHOT_SQL.format(ids=",".join(f"'{p}'" for p in pids))) or "[]")
    b_types = set(auth["b_types"])
    for row in rows:
        value = adopted(row, b_types)
        row["adopted"] = None if value is None else str(jis(value))
    logs = subprocess.run(["docker", "logs", N["worker"]], capture_output=True, text=True)
    text = logs.stdout + logs.stderr
    record["worker_log"] = dict(received=text.count("] received"), succeeded=text.count("] succeeded in"),
                                raised=text.count("] raised"), tracebacks=text.count("Traceback"))
    record["finished_at_utc"] = now()
    write_private(PRIVATE / f"snapshot-{variant}.json", dict(record=record, rows=rows))
    state.setdefault("runs", {})[variant] = {
        "finished_at_utc": record["finished_at_utc"],
        "projects": {s: {k: v for k, v in i.items() if not k.startswith("_")} for s, i in record["projects"].items()},
        "worker_log": record["worker_log"]}
    save_state(state)
    print(json.dumps(state["runs"][variant], ensure_ascii=False, indent=1))


def D(value):
    return None if value is None else Decimal(str(value))


def compare():
    """非公開の手計算と照合する。

    期待値の出所（11-10 の手計算・製品コード不使用）:
      壁・床板   qty-handcalc-wall-slab.json の expected_standard（東西が先・別の階も判定・同じ種類で切る）
                 と expected_if_ns_walls_first（南北が先）
      基礎       qty-handcalc-foundation.json の alt_reading_column_before_foundation_beam（柱を通す）
                 と expected_area（基礎梁を通す）。expected_area が一致しない 13 件は alt_reading_gross_contact
                 （相手の外形で接続を測る読み）も記録する
      架構       qty-handcalc-frame.json の基準の 133 部材（expected）。462a2e57 の梁 7 件（壁の面から面の内法）
                 と床板 15 件の wall_type_reading_reference（壁の上は面積によらず底面にしない）は壁式構造で照合
    """
    snaps = {v: json.loads((PRIVATE / f"snapshot-{v}.json").read_text()) for v in VARIANTS
             if (PRIVATE / f"snapshot-{v}.json").exists()}
    rows = {v: {r["id"]: r for r in s["rows"]} for v, s in snaps.items()}
    wall_slab = json.loads((HANDCALC / "qty-handcalc-wall-slab.json").read_text())
    foundation = json.loads((HANDCALC / "qty-handcalc-foundation.json").read_text())
    frame = json.loads((HANDCALC / "qty-handcalc-frame.json").read_text())

    checks = []  # (variant, source, project, type, id, name, expected, product, extra)

    def add(variant, source, project, mtype, mid, name, expected, extra=None):
        row = rows.get(variant, {}).get(mid)
        product = None if row is None else row["adopted"]
        checks.append(dict(variant=variant, source=source, project=project[:8], type=mtype, id=mid, name=name,
                           expected=None if expected is None else str(D(expected)),
                           product=product, found=row is not None,
                           locked=bool(row and row["is_locked"]), extra=extra or {}))

    for m in wall_slab["members"]:
        if "expected_standard" not in m:
            continue
        add("default", "wall_slab_ew", m["project"], m["type"], m["id"], m["name"], m["expected_standard"],
            {"hand_verdict_1110": m["verdict"]})
        add("ns_first", "wall_slab_ns", m["project"], m["type"], m["id"], m["name"], m["expected_if_ns_walls_first"],
            {"hand_verdict_1110": m["verdict"]})
    for m in foundation["all_members"]:
        extra = {"hand_verdict_1110": m["verdict"], "gross_reading": m.get("alt_reading_gross_contact")}
        if m["type"] == "FGB":
            add("default", "foundation_column_through", m["project_id"], "FGB", m["member_id"], m["name"],
                m["alt_reading_column_before_foundation_beam"], extra)
        else:
            add("default", "foundation_fnd", m["project_id"], m["type"], m["member_id"], m["name"], m["expected_area"],
                extra)
        add("beam_through", "foundation_beam_through", m["project_id"], m["type"], m["member_id"], m["name"],
            m["expected_area"], extra)
    for m in frame["baseline_45e3180f"]["members"]:
        add("default", "frame_baseline", "45e3180f", m["type"], m["id"], m["name"], m["expected"])
    real = frame["real_462a2e57"]
    ids_by_prefix = {}
    for variant_rows in rows.values():
        for mid in variant_rows:
            ids_by_prefix.setdefault(mid[:8], set()).add(mid)
    for b in real["beams"]:
        candidates = ids_by_prefix.get(b["id8"], set())
        mid = next(iter(candidates)) if len(candidates) == 1 else b["id8"]
        add("wall", "frame_462_beams_wall", "462a2e57", b["type"], mid, b["id8"], b["expected"],
            {"hand_verdict_1110": b.get("verdict")})
    for s in real["slabs"]:
        if s.get("wall_type_reading_reference") is None:
            continue
        add("wall", "frame_462_slabs_wall", "462a2e57", s["type"], s["id"], s["name"], s["wall_type_reading_reference"],
            {"hand_verdict_1110": s.get("verdict"), "rahmen_expected": s.get("expected")})

    tolerance = Decimal("0.01")
    for c in checks:
        if not c["found"] or c["expected"] is None or c["product"] is None:
            c["result"] = "no_value"
        else:
            diff = Decimal(c["product"]) - Decimal(c["expected"])
            c["diff"] = str(diff)
            c["result"] = "match" if abs(diff) <= tolerance else "mismatch"
            if c["result"] == "mismatch" and c["extra"].get("gross_reading") is not None \
                    and c["source"] in ("foundation_beam_through", "foundation_fnd") \
                    and abs(Decimal(c["product"]) - D(c["extra"]["gross_reading"])) <= tolerance:
                c["result"] = "match_gross_reading"

    summary = {}
    for c in checks:
        key = f'{c["variant"]} {c["source"]} {c["project"]} {c["type"]}'
        s = summary.setdefault(key, dict(n=0, match=0, match_gross_reading=0, mismatch=0, no_value=0, locked=0,
                                         product_total=Decimal(0), expected_total=Decimal(0)))
        s["n"] += 1
        s[c["result"]] += 1
        s["locked"] += int(c["locked"])
        if c["result"] != "no_value":
            s["product_total"] += Decimal(c["product"])
            s["expected_total"] += Decimal(c["expected"])
    summary = {k: {a: (str(b) if isinstance(b, Decimal) else b) for a, b in v.items()} for k, v in sorted(summary.items())}
    totals = {}
    for c in checks:
        t = totals.setdefault(c["variant"], dict(n=0, match=0, match_gross_reading=0, mismatch=0, no_value=0))
        t["n"] += 1
        t[c["result"]] += 1
    write_private(PRIVATE / "compare-detail.json", dict(checks=checks, summary=summary, totals=totals))

    state = load_state() if STATE.exists() else {}
    result = dict(
        generated_at_utc=now(), commit=state.get("commit"), backend_tree=state.get("backend_tree"),
        image=IMAGE, image_id=state.get("image_ids", {}).get(IMAGE), dump_sha256=state.get("dump_sha256"),
        restore=state.get("restore"), alembic=state.get("alembic_after_entrypoint"),
        runs={v: {"projects": {s: {k: i.get(k) for k in ("members", "put_settings", "post_status", "final_status",
                                                         "seconds", "has_error", "calculation_settings",
                                                         "base_slab_candidates", "floors_share_elevation")}
                               for s, i in r["projects"].items()},
                  "worker_log": r["worker_log"]}
              for v, r in state.get("runs", {}).items()},
        comparison=dict(totals=totals, by_variant_source_project_type=summary),
        private_detail=str(PRIVATE / "compare-detail.json"),
        note="部材別の値・名前は顧客のデータなので非公開の private_detail にだけ置く。ここは件数・合計・時間だけ。")
    RESULT.write_text(json.dumps(result, ensure_ascii=False, indent=1))
    print(json.dumps(dict(totals=totals, summary=summary), ensure_ascii=False, indent=1))


def down():
    state = load_state() if STATE.exists() else {}
    names = [n for n in sh(["docker", "ps", "-a", "--format", "{{.Names}}"]).splitlines() if n.startswith(PREFIX)]
    for name in names:
        subprocess.run(["docker", "rm", "-f", "-v", name], capture_output=True, timeout=180)
    for net in [n for n in sh(["docker", "network", "ls", "--format", "{{.Name}}"]).splitlines() if n.startswith(PREFIX)]:
        subprocess.run(["docker", "network", "rm", net], capture_output=True, timeout=60)
    left = [n for n in sh(["docker", "ps", "-a", "--format", "{{.Names}}"]).splitlines() if n.startswith(PREFIX)]
    nets = [n for n in sh(["docker", "network", "ls", "--format", "{{.Name}}"]).splitlines() if n.startswith(PREFIX)]
    src = SCRATCH / "src"
    if src.exists():
        shutil.rmtree(src)
    after = dict(containers_left=left, networks_left=nets, compose_is_public_six=compose_members() == PUBLIC,
                 public_unchanged=(state.get("public_before") == public_state()) if state else None,
                 image_unchanged=(sh(["docker", "image", "inspect", IMAGE, "--format", "{{.Id}}"])
                                  == state.get("image_ids", {}).get(IMAGE)) if state else None,
                 source_removed=not src.exists(), finished_at_utc=now())
    if state:
        state["down"] = after
        save_state(state)
        if RESULT.exists():
            result = json.loads(RESULT.read_text())
            result["cleanup"] = after
            RESULT.write_text(json.dumps(result, ensure_ascii=False, indent=1))
    print(json.dumps(after, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command == "up" and len(sys.argv) == 3:
        up(sys.argv[2])
    elif command == "run" and len(sys.argv) == 3:
        run(sys.argv[2])
    elif command == "compare":
        compare()
    elif command == "down":
        down()
    else:
        print(__doc__)
        sys.exit(2)
