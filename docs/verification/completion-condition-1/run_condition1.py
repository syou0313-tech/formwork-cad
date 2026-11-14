#!/usr/bin/env python3
"""完成の条件 1（数量が正しい）: 照合用の案件を公開中のコードで再計算し、独立の手計算と部材別に突き合わせる。

  python3 run_condition1.py up <commit>     # 隔離の網・DB の復元（公開環境の最新の退避）・redis・API・処理担当
  python3 run_condition1.py run <variant>   # 設定を HTTP で書き、案件を HTTP → 処理担当で再計算し、
                                            # 部材の数量と計算根拠を非公開の場所に保存
  python3 run_condition1.py compare         # 非公開の手計算（handcalc_general.py の出力）と部材別に照合
  python3 run_condition1.py regress <直す前の commit> <直した commit>
                                            # 2 つの版の run regression（全部の案件の再計算）を部材ごとに比べる
  python3 run_condition1.py watch           # 退避の全部の案件で、図面の文字を読ませてから見張りを読む（数量は
                                            # 変えない・2026-11-13）。図面の写しは FWC1_UPLOADS（作業場所の写し）で渡す
  python3 run_condition1.py down            # 片付け（この道具の fwc1-db・redis・api・worker と網だけ）
  （版を変えて up し直す時は、down の後に state.json を state-<commit>.json へ移す）

variant（積算の設定）:
  default     設定を書かない（既定＝ラーメン構造・東西が先・柱を通す・別の階も判定）。基準の案件と排水処理棟
  wall_base   排水処理棟を「壁式構造」にし、耐圧盤（図面の記号 FS）の床板 4 枚を「底盤」（'base'）にする。
              図面（排水処理棟・排水処理槽の構造図）に柱が無く、FS は耐圧盤と書かれている（README）

守ること: 公開中のスタック（formwork-*-dev）には触れない。網は --internal でポートを公開しない。イメージは compose の
ラベルの無いもの（postgis/postgis:17-3.5・redis:7-alpine・formwork-cad-backend:constraints-check-20261110＝公開中と
同じ pip freeze を 2026-11-12 に確かめた）。ソースは指定の commit を git archive で凍結して読み取り専用でマウントする。
AI のキーは空。トークンは使い捨ての API コンテナの中で合成の鍵で署名し、このプロセスのメモリにだけ置く。
部材別の値・名前は顧客のデータなので非公開の場所（PRIVATE、権限 700）にだけ書き、リポジトリの結果（RESULT）には
件数・合計・時間だけを書く。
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
DUMP = Path(os.environ.get("FWC1_DUMP")
            or "/home/syou/backups/formwork-cad/real-reading-5-outlim-deploy/pre-deploy-20261111T195019Z.sql.gz")
PRIVATE = Path("/home/syou/backups/formwork-cad/completion-condition-1")
SCRATCH = Path(os.environ.get("FWC1_SCRATCH") or "/home/syou/.claude/jobs/0c6cba2a/tmp/fwc1")
STATE = SCRATCH / "state.json"
# 岐阜薬科大学（試用の取込の退避）は別の記録へ（反映の道具が読む condition1-result.json を上書きしない）
RESULT = Path(os.environ.get("FWC1_RESULT") or HERE / "condition1-result.json")
DETAIL_NAME = ("compare-detail.json" if RESULT.name == "condition1-result.json"
               else f"compare-detail-{RESULT.stem}.json")
IMAGE = "formwork-cad-backend:constraints-check-20261110"
DB_IMAGE = "postgis/postgis:17-3.5"
REDIS_IMAGE = "redis:7-alpine"
PREFIX = "fwc1-"
NET = PREFIX + "net"
N = {k: PREFIX + k for k in ("db", "redis", "api", "worker")}
# 自分の容器と網だけを扱う（頭の fwc1- が同じ run_backend_tests.py の fwc1-engine-* を止めない。2026-11-13 に
# 並べて流した試験の容器を down が消した）。答えの棚（shelf.py）は N・NET を差し替えるので、呼ぶ時に作る
def own_names():
    return set(N.values())
DB_NAME = "formwork_dev"
PUBLIC = sorted(["formwork-db-dev", "formwork-redis-dev", "formwork-backend-dev", "formwork-celery-dev",
                 "formwork-frontend-dev", "formwork-ngrok-dev"])
P = {
    "45e3180f": "45e3180f-0de0-46a4-9c49-8ee8b5026b5d",  # 基準の 157 部材
    "462a2e57": "462a2e57-3bba-4295-b062-b3ea33d8a704",  # 壁の多い排水処理棟（49 部材）
    # 岐阜薬科大学の構造図一式を試用の隔離環境で読み取った結果（2,093 部材）。公開 DB には無く、
    # 試用の退避 intake-20261111/trial-j/stack-j-db-after-answer-check-2.sql.gz にある（FWC1_DUMP で渡す）
    "d90de039": "d90de039-d6ae-4a39-98f6-613a1f4a38f0",
}
OPTION_KEYS = ("structure_type", "same_type_order", "foundation_beam_column", "cross_floor_contacts")
# 図面で耐圧盤（FS40A・FS30A・FS50）と書かれた床板。id だけを書く（名前は顧客のデータ）
BASE_SLABS = ["9bcf5ed7-a318-4c2a-8e9b-d3bc2528143b", "24e30cf5-c8d5-482e-aaec-3ccb20b52595",
              "04bc6783-9776-453a-a804-aa47d6c08f41", "1c3e9f06-90f0-430e-b5a8-a592bcb89918"]
VARIANTS = {
    "default": {"45e3180f": None, "462a2e57": None},  # None = 設定を書かない
    "wall_base": {"462a2e57": {"structure_type": "wall"}},
    # 退避にある全部の案件を、それぞれの設定のまま再計算する（直す前と後の版で数量が変わらないことの確かめ）
    "regression": "ALL",
    "gifu": {"d90de039": None},  # 設定を書かない（案件の設定は既定のまま＝ラーメン構造・東西が先・柱を通す）
}
# 再計算の受付は、部材の形の指紋が前と同じで「要再計算」の印も無い案件の計算を省き、前の値を残す（キャッシュ）。
# 試用の退避の案件は印が無く、値は退避を取った時の版のもの。今の版の値で照合するため、隔離環境の複製の案件に
# 「要再計算」の印を付けてから再計算させる（公開中の要再計算の 14 案件と同じ状態。公開環境には触れない）
FORCE_FULL = {"gifu"}
HANDCALC = {  # (variant, 案件) → 非公開の手計算の出力
    ("default", "45e3180f"): "hc-45e3180f-rahmen-ew.json",
    ("default", "462a2e57"): "hc-462a2e57-rahmen-ew.json",
    ("wall_base", "462a2e57"): "hc-462a2e57-wall-base-ew.json",
    ("gifu", "d90de039"): "hc-d90de039-rahmen-ew.json",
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
REASONS_SQL = """
select coalesce(json_agg(t order by t.member_id, t.calculation_type, t.created_at), '[]'::json) from (
select r.member_id::text member_id, r.calculation_type, r.rule_applied, r.input_values, r.output_value, r.reasoning,
       r.created_at::text created_at
from calculation_reasons r where r.project_id::text in ({ids})) t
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


# 図面の写しの置き場（答えの棚が図面の文字を読ませる時だけ、作業場所の中の写しを渡す・2026-11-12 見張りの段 2）。
# None なら、これまでどおり空の tmpfs。watch は FWC1_UPLOADS（公開環境の図面の作業場所の写し・公開中の置き場は渡さない）
UPLOADS = os.environ.get("FWC1_UPLOADS") or None


def base(cpus):
    uploads = (["--mount", f"type=bind,source={UPLOADS},target=/app/uploads"] if UPLOADS
               else ["--tmpfs", f"/app/uploads:uid={os.getuid()},gid={os.getgid()},mode=700"])
    args = ["docker", "run", "--pull", "never", "--network", NET, "--cpus", cpus,
            "--user", f"{os.getuid()}:{os.getgid()}", "--read-only", "--tmpfs", "/tmp",
            "--mount", f"type=bind,source={SCRATCH / 'src' / 'backend'},target=/app,readonly",
            *uploads, "-w", "/app"]
    for item in [f"DATABASE_URL=postgresql://postgres:synthetic-only@{N['db']}:5432/{DB_NAME}",
                 f"REDIS_URL=redis://{N['redis']}:6379/0", "DEBUG=true", "CORS_ORIGINS=http://localhost:3800",
                 "JWT_SECRET_KEY=synthetic-c1-only-not-a-secret", "ACCESS_TOKEN_EXPIRE_MINUTES=600",
                 "AI_PROVIDER=anthropic", "ANTHROPIC_API_KEY=", "GEMINI_API_KEY=", "OPENAI_API_KEY=", "SENTRY_DSN=",
                 "LOCAL_TRIAL_LIVE_ENABLED=false", "LOCAL_TRIAL_ENV_ORGANIZATION_ID=",
                 "PYTHONDONTWRITEBYTECODE=1", "HOME=/tmp"]:
        args += ["-e", item]
    # 体積の照合を、覚えた箱の差の体積と ST_Volume の両方で測る（答えの棚が FWC1_VERIFY_BOTH=1 で頼む・2026-11-14 壁打ち。
    # 利用者の再計算と同じ速い道を既定にし、棚の全部の再計算だけ独立の測り直しを残す）
    if os.environ.get("FWC1_VERIFY_BOTH") == "1":
        args += ["-e", "CALC_VERIFY_VOLUME_BOTH=1"]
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
    assert not [n for n in existing if n in own_names()], "fwc1- containers already exist"
    assert not [n for n in sh(["docker", "network", "ls", "--format", "{{.Name}}"]).splitlines()
                if n == NET], "fwc1- network already exists"
    SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)
    full = sh(["git", "-C", str(WORKTREE), "rev-parse", f"{commit}^{{commit}}"])
    state: dict = dict(started_at_utc=now(), commit=full, public_before=public_state(), label_checks=[], image_ids={})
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
    state["dump"] = str(DUMP)
    digest = hashlib.sha256()
    with open(DUMP, "rb") as handle:  # 大きな写しを全部メモリに読まない
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    state["dump_sha256"] = digest.hexdigest()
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
                            hashed_password=get_password_hash("synthetic-c1-only"), role="owner", is_active=True)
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
    if method in ("POST", "PUT", "PATCH"):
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
    """画面・帳票が採用する値（ロックは人の値、B の型は幾何 B、ほかは A）"""
    if row["is_locked"]:
        return row["formwork_area"]
    if row["type"] in b_types and row["formwork_area_sfcgal"] is not None:
        return row["formwork_area_sfcgal"]
    return row["formwork_area"]


def base_slab_ids():
    """耐圧盤の床板 4 枚が、排水処理棟の床板として復元した DB にあること"""
    rows = psql(f"select m.id::text from members m join floors f on f.id = m.floor_id "
                f"where f.project_id = '{P['462a2e57']}' and m.type = 'SLB' and not coalesce(m.is_deleted,false)")
    ids = set(rows.splitlines())
    assert all(i in ids for i in BASE_SLABS), "耐圧盤の床板が見つからない"
    return list(BASE_SLABS)


def volume_checks(text):
    """処理担当の記録から、案件ごとの体積の照合の行と、その段にかかった秒（差分の計算の終わり → 照合の行）を拾う。
    2026-11-14: 柱が基礎梁を貫くと ST_Volume が重くなり、岐阜で照合が約 5 分から 18.5 分に延びた。直した後の速さを写しでも見る"""
    out, current, done_at = [], None, None
    for line in text.splitlines():
        if not line.startswith("[") or ": " not in line:
            continue
        try:
            stamp = datetime.datetime.strptime(line[1:24], "%Y-%m-%d %H:%M:%S,%f").timestamp()
        except ValueError:
            continue
        if "Starting optimized pipeline for " in line:
            current, done_at = line.rsplit("for ", 1)[1].strip()[:8], None
        elif "Batch net geometry calculation completed" in line:
            done_at = stamp
        elif "体積の照合" in line:
            out.append(dict(project=current, seconds=round(stamp - done_at, 1) if done_at else None,
                            text=line.split("体積の照合", 1)[1][:200]))
    return out


def run(variant):
    assert variant in VARIANTS, variant
    state = load_state()
    guard()
    targets = VARIANTS[variant]
    skipped = []
    if targets == "ALL":
        # 組織の無い案件（試験の残り）は API から計算できないので対象外として記録する
        everything = psql("select distinct f.project_id::text from members m join floors f on f.id = m.floor_id "
                          "join projects p on p.id = f.project_id "
                          "where not coalesce(m.is_deleted,false) and p.organization_id is not null order by 1").splitlines()
        skipped = psql("select distinct f.project_id::text from members m join floors f on f.id = m.floor_id "
                       "join projects p on p.id = f.project_id "
                       "where not coalesce(m.is_deleted,false) and p.organization_id is null order by 1").splitlines()
        P.update({pid[:8]: pid for pid in everything})
        targets = {pid[:8]: None for pid in everything}
    pids = [P[s] for s in targets]
    code = TOKEN_CODE.replace("PROJECT_IDS", json.dumps(sorted(set(P.values()))))
    auth = json.loads(sh(["docker", "exec", "-i", N["api"], "python", "-B", "-"], stdin=code).splitlines()[-1])
    tokens = {org: item.pop("token") for org, item in auth["orgs"].items()}  # メモリにだけ置く
    assert auth["ai_keys_empty"] and not auth["live"], auth
    url = state["api_url"]
    record: dict = dict(variant=variant, started_at_utc=now(), auth=auth, projects={},
                        skipped_no_organization=[pid[:8] for pid in skipped])

    for short, options in targets.items():
        pid = P[short]
        token = tokens[auth["project_org"][pid]]
        item = record["projects"].setdefault(short, {"members": int(state["member_counts"].get(pid, 0))})
        if options is not None:
            payload = {key: options.get(key) for key in OPTION_KEYS}  # 書かないキーは null（既定に戻す）
            status, body = call(url, token, "PUT", f"/api/projects/{pid}", {"settings": payload})
            item["put_settings"] = dict(status=status, payload=payload)
            assert status == 200, body[:400]
        if variant == "wall_base" and short == "462a2e57":
            item["base_slabs"] = []
            for mid in base_slab_ids():
                status, body = call(url, token, "PATCH", f"/api/members/{mid}",
                                    {"changes": {"bottom_face_policy": "base"}, "expected": {"bottom_face_policy": None}})
                item["base_slabs"].append(dict(id=mid, status=status))
                assert status == 200, body[:400]
        status, body = call(url, token, "GET", f"/api/projects/{pid}/readiness", timeout=120)
        readiness = json.loads(body) if status == 200 else {}
        items = {i.get("key"): i for i in readiness.get("items", [])} if isinstance(readiness, dict) else {}
        item["readiness_status"] = status
        item["calculation_settings"] = (items.get("calculation_settings") or {}).get("settings")
        item["base_slab_candidates"] = (items.get("base_slab_candidates") or {}).get("count")

    def recalc(short):
        pid = P[short]
        token = tokens[auth["project_org"][pid]]
        item = record["projects"][short]
        if variant in FORCE_FULL:
            psql(f"UPDATE projects SET calculation_stale_at = now(), "
                 f"calculation_stale_reason = '照合（隔離環境）: 今の版で全部を計算する' WHERE id = '{pid}'")
            item["forced_full_calculation"] = True
        status, body = call(url, token, "POST", f"/api/projects/{pid}/calculation/recalc")
        item["post_status"] = status
        if status != 202:
            item["rejection"] = body[:400].decode("utf-8", "replace")
            return
        accepted = json.loads(body)
        started, task = time.monotonic(), {}
        # 岐阜薬科大学（2,093 部材）は全部を計算すると 40 分を超える（形の作り直しだけで 16 分）。上限は 2 時間
        while time.monotonic() - started < 7200:
            code_, body = call(url, token, "GET", f"/api/spatial-calc/tasks/{accepted['task_id']}", timeout=30)
            task = json.loads(body) if code_ == 200 else {"status": f"HTTP {code_}"}
            if str(task.get("status", "")).upper().endswith(("COMPLETED", "FAILED", "CANCELLED")):
                break
            time.sleep(2)
        item.update(task_id=accepted.get("task_id"), seconds=round(time.monotonic() - started, 1),
                    final_status=str(task.get("status")), has_error=bool(task.get("error")),
                    result_status=(task.get("result") or {}).get("status"),
                    error=str(task.get("error"))[:400] if task.get("error") else None)
        print(variant, "recalc", short, item["members"], item["final_status"], item["seconds"], flush=True)

    for short in targets:
        recalc(short)

    ids = ",".join(f"'{p}'" for p in pids)
    rows = json.loads(psql(SNAPSHOT_SQL.format(ids=ids)) or "[]")
    b_types = set(auth["b_types"])
    for row in rows:
        value = adopted(row, b_types)
        row["adopted"] = None if value is None else str(jis(value))
    logs = subprocess.run(["docker", "logs", N["worker"]], capture_output=True, text=True)
    text = logs.stdout + logs.stderr
    record["worker_log"] = dict(received=text.count("] received"), succeeded=text.count("] succeeded in"),
                                raised=text.count("] raised"), tracebacks=text.count("Traceback"),
                                volume_checks=volume_checks(text))
    record["finished_at_utc"] = now()
    if variant == "regression":
        # 版ごとに残す（根拠は量が多いので取らない）
        record["commit"] = state["commit"]
        write_private(PRIVATE / f"product-regression-{state['commit'][:7]}.json", dict(record=record, rows=rows))
    else:
        reasons = json.loads(psql(REASONS_SQL.format(ids=ids), timeout=900) or "[]")
        write_private(PRIVATE / f"product-{variant}.json", dict(record=record, rows=rows))
        write_private(PRIVATE / f"reasons-{variant}.json", reasons)
    state.setdefault("runs", {})[variant] = {
        "finished_at_utc": record["finished_at_utc"],
        "projects": {s: {k: v for k, v in i.items() if k != "base_slabs"} for s, i in record["projects"].items()},
        "worker_log": record["worker_log"]}
    save_state(state)
    print(json.dumps(state["runs"][variant], ensure_ascii=False, indent=1))


def compare():
    """部材別・0.01㎡ で突き合わせる。詳細（部材の名前と値）は非公開、リポジトリには件数と合計だけ"""
    state = load_state()
    detail, summary = [], {}
    for (variant, short), name in HANDCALC.items():
        product_file = PRIVATE / f"product-{variant}.json"
        # この隔離環境で流した設定だけを比べる（別の退避で流した設定の値を混ぜない）
        if not product_file.exists() or variant not in state.get("runs", {}):
            continue
        product = {r["id"]: r for r in json.loads(product_file.read_text())["rows"]}
        hand = json.loads((PRIVATE / name).read_text())
        key = f"{variant} {short}"
        s = summary.setdefault(key, {"handcalc": name, "structure": hand["structure"], "order": hand["order"],
                                     "n": 0, "match": 0, "mismatch": 0, "no_value": 0, "by_type": {},
                                     "product_total": Decimal(0), "expected_total": Decimal(0)})
        for m in hand["members"]:
            if m.get("project_id") != P[short]:
                continue
            p = product.get(m["id"], {})
            value = p.get("adopted")
            exp = Decimal(m["expected"]) if "expected" in m else None
            if exp is None or value is None:
                verdict = "no_value"
            else:
                verdict = "match" if Decimal(value) == exp else "mismatch"
            s["n"] += 1
            s[verdict] += 1
            t = s["by_type"].setdefault(m["type"], {"n": 0, "match": 0})
            t["n"] += 1
            t["match"] += verdict == "match"
            if exp is not None:
                s["expected_total"] += exp
            if value is not None:
                s["product_total"] += Decimal(value)
            detail.append(dict(variant=variant, project=short, id=m["id"], type=m["type"], name=m["name"],
                               expected=m.get("expected"), raw=m.get("raw"), product=value, verdict=verdict,
                               locked=p.get("is_locked"), bottom_face_policy=p.get("bottom_face_policy")))
    for s in summary.values():
        s["product_total"] = str(s["product_total"])
        s["expected_total"] = str(s["expected_total"])
    write_private(PRIVATE / DETAIL_NAME, dict(detail=detail, summary=summary))
    result = dict(generated_at_utc=now(), commit=state.get("commit"), backend_tree=state.get("backend_tree"),
                  source_digest=state.get("source_digest"), dump_sha256=state.get("dump_sha256"),
                  alembic=state.get("alembic_after_entrypoint"), image_ids=state.get("image_ids"),
                  runs=state.get("runs"), summary=summary,
                  private_detail=str(PRIVATE / DETAIL_NAME),
                  note="部材別の値・名前は顧客のデータなので非公開の private_detail にだけ置く。ここは件数・合計・時間だけ。")
    RESULT.write_text(json.dumps(result, ensure_ascii=False, indent=1))
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    for d in detail:
        if d["verdict"] != "match":
            print("NOT MATCH", d["variant"], d["project"], d["type"], d["id"][:8], "expected", d["expected"],
                  "raw", d["raw"], "product", d["product"])


def regress(old_commit, new_commit):
    """直す前と後の版で、退避の全部の案件を再計算した値を部材ごとに比べる（変化 0 を確かめる）"""
    def load(commit):
        files = sorted(PRIVATE.glob(f"product-regression-{commit[:7]}*.json"))
        assert len(files) == 1, (commit, files)
        return json.loads(files[0].read_text())

    old, new = load(old_commit), load(new_commit)
    a = {r["id"]: r for r in old["rows"]}
    b = {r["id"]: r for r in new["rows"]}
    fields = ("adopted", "formwork_area", "formwork_area_sfcgal", "concrete_volume", "is_locked", "bottom_face_policy")
    changed = []
    for mid in sorted(set(a) | set(b)):
        x, y = a.get(mid), b.get(mid)
        if x is None or y is None:
            changed.append(dict(id=mid, missing_in="old" if x is None else "new"))
            continue
        diff = {f: (x.get(f), y.get(f)) for f in fields if x.get(f) != y.get(f)}
        if diff:
            changed.append(dict(id=mid, project=x.get("project_id"), type=x.get("type"), diff=diff))
    statuses = {short: (old["record"]["projects"][short].get("final_status"),
                        new["record"]["projects"][short].get("final_status"))
                for short in sorted(set(old["record"]["projects"]) | set(new["record"]["projects"]))}
    summary = dict(old_commit=old["record"].get("commit"), new_commit=new["record"].get("commit"),
                   projects=len(statuses), members=len(set(a) | set(b)), changed_members=len(changed),
                   all_completed=all(s == ("COMPLETED", "COMPLETED") for s in statuses.values()),
                   # 底盤（'base'・順序が基礎になる）と、計上しない（'exclude'・土間など。順序は床板のまま）の床板の数
                   base_slab_marked_members=sum(1 for r in new["rows"] if r.get("bottom_face_policy") == "base"),
                   ground_slab_marked_members=sum(1 for r in new["rows"] if r.get("bottom_face_policy") == "exclude"
                                                  and r.get("type") in ("SLB", "SLA")),
                   worker_log={"old": old["record"]["worker_log"], "new": new["record"]["worker_log"]},
                   seconds={short: (old["record"]["projects"][short].get("seconds"),
                                    new["record"]["projects"][short].get("seconds")) for short in statuses})
    # 2 つの流しが同じ退避を使ったこと（up の時に取った退避の指紋。down の後に state-<commit>.json へ移した状態の記録）
    dumps = {}
    for commit in (old_commit, new_commit):
        path = SCRATCH / f"state-{commit[:7]}.json"
        dumps[commit[:7]] = json.loads(path.read_text()).get("dump_sha256") if path.exists() else None
    same_dump = len(set(dumps.values())) == 1 and None not in dumps.values()
    summary["dump_sha256_by_commit"] = dumps
    write_private(PRIVATE / "regression-detail.json", dict(summary=summary, changed=changed, statuses=statuses))
    # 比べの記録（反映の道具が読む）。compare を流していない時（全案件の比べだけの時）も作る（2026-11-13）
    result = (json.loads(RESULT.read_text()) if RESULT.exists()
              else dict(generated_at_utc=now(), note="全案件の再計算の比べだけの記録（件数・合計・時間だけ）。部材ごとの値は非公開の "
                                                     "regression-detail.json と product-regression-*.json"))
    result["regression"] = summary
    if same_dump:
        result.setdefault("dump_sha256", next(iter(dumps.values())))
    assert same_dump and result.get("dump_sha256") == next(iter(dumps.values())), f"2 つの流しの退避が違う・不明: {dumps}"
    RESULT.write_text(json.dumps(result, ensure_ascii=False, indent=1))
    print(json.dumps(summary, ensure_ascii=False, indent=1))


def watch():
    """退避の全部の案件（組織のある案件）で、図面の文字を読ませ（製品の流れ: HTTP → 処理担当・AI を使わない）、
    見張りを読む。案件ごとの疑いの数（見張りの種類ごと）と、梁の天端の疑い・確かめた項目を残す（数量は変えない）。
    反映の前に「新しい見張りが公開中の案件に何を出すか」を数える（2026-11-13・括弧つきの梁）"""
    state = load_state()
    guard()
    assert UPLOADS, "FWC1_UPLOADS（図面の写し）が無い"
    pids = psql("select id::text from projects where organization_id is not null order by 1").splitlines()
    code = TOKEN_CODE.replace("PROJECT_IDS", json.dumps(pids))
    auth = json.loads(sh(["docker", "exec", "-i", N["api"], "python", "-B", "-"], stdin=code).splitlines()[-1])
    tokens = {org: item.pop("token") for org, item in auth["orgs"].items()}  # メモリにだけ置く
    assert auth["ai_keys_empty"] and not auth["live"], auth
    url = state["api_url"]
    record: dict = dict(started_at_utc=now(), commit=state["commit"], projects={})
    # 見張りの結果の全文（2026-11-14: 帳票の文を直す前と後の部品に同じ中身を当てて、見え方の違いを数えるため）。
    # 問いの題・文・柱の符号を含むので非公開の側だけ
    full: dict = {}
    for pid in pids:
        token = tokens[auth["project_org"][pid]]
        item = record["projects"].setdefault(pid[:8], {})
        drawings = int(psql(f"select count(*) from drawings where project_id = '{pid}'") or 0)
        item["drawings"] = drawings
        if drawings:
            status, body = call(url, token, "POST", f"/api/projects/{pid}/watch/read-words", timeout=60)
            assert status == 202, body[:300]
            task_id = json.loads(body)["task_id"]
            started = time.monotonic()
            while time.monotonic() - started < 1800:
                code_, body = call(url, token, "GET", f"/api/spatial-calc/tasks/{task_id}", timeout=60)
                task = json.loads(body) if code_ == 200 else {}
                if task.get("status") in ("COMPLETED", "FAILED"):
                    item["words"] = dict(status=task["status"], seconds=round(time.monotonic() - started, 1))
                    break
                time.sleep(2)
        status, body = call(url, token, "GET", f"/api/projects/{pid}/watch", timeout=900)
        assert status == 200, body[:300]
        data = json.loads(body)
        full[pid[:8]] = data
        item["error"] = data.get("error")
        item["words_state"] = data.get("words")
        item["suspicions"] = len(data["suspicions"])
        item["unresolved"] = data["totals"]["unresolved"]
        item["by_kind"] = {}
        for row in data["suspicions"]:
            item["by_kind"][row["kind"]] = item["by_kind"].get(row["kind"], 0) + 1
        tops = [row for row in data["suspicions"] if row["kind"] == "beam_tops"]
        item["beam_tops"] = [dict(key=row["key"].split(":")[1], title=row["title"], details=row.get("details"),
                                  count=(row.get("fix") or {}).get("count")) for row in tops]
        item["beam_top_checks"] = [dict(result=c["result"], detail=c["detail"]) for c in data["checks"]
                                   if c["watch"] == "beam_tops"]
        # 梁と床板の上下（2026-11-13・反省の台帳 12）: 新しい見張りが公開中の案件に何を出すか
        slabs = [row for row in data["suspicions"] if row["kind"] == "slab_tops"]
        item["slab_tops"] = [dict(key=row["key"].split(":")[1], title=row["title"], details=row.get("details"),
                                  count=(row.get("fix") or {}).get("count")) for row in slabs]
        item["slab_top_checks"] = [dict(result=c["result"], detail=c["detail"]) for c in data["checks"]
                                   if c["watch"] == "slab_tops"]
        # 床板の天端の凡例（2026-11-13・案 B）: 凡例のある頁の数と、出した質問（取れない範囲も確かめた項目に残る）
        legends = [row for row in data["suspicions"] if row["kind"] == "slab_legend"]
        item["slab_legend"] = [dict(key=row["key"].split(":")[1], title=row["title"], details=row.get("details"),
                                    count=(row.get("fix") or {}).get("count")) for row in legends]
        item["slab_legend_checks"] = [dict(result=c["result"], detail=c["detail"]) for c in data["checks"]
                                      if c["watch"] == "slab_legend"]
        # 反映 1 回目の表（2026-11-14・壁打ちの決め）: (a) 数えすぎの恐れの側の欄（底盤の候補など・帳票の未確定の文に足す量）、
        # (b) 図面に有る階・部材にならない符号の疑い（題は顧客の符号を含むので非公開の側だけ）、(c) 承認済みの案件か
        # （承認済みの帳票には未確定の文も未回答の前提も出さない＝export_notice の作り）
        over = data.get("overcount") or {}
        item["overcount"] = dict(items=len(over.get("items") or []), totals=over.get("totals"), stale=over.get("stale"))
        item["drawing_set_titles"] = [row["title"] for row in data["suspicions"] if row["kind"] == "drawing_set"]
        item["import_discards_titles"] = [row["title"] for row in data["suspicions"] if row["kind"] == "import_discards"]
        # 最下階の柱・基礎柱の問い（2026-11-14・反映の計画に案件ごとの問いの文の実物と量を載せる。題と詳しい文は柱の符号を
        # 含み得るので非公開の側だけ・公開の要約は数だけ）
        # 2026-11-14 壁打ちの画面の文の直し: 本文（3 行）・見込みの文（amount_note）・選択肢の効き目も残し、反映の計画に
        # 実物の文を載せる。合計（「量の分かる不足はありません」の文の材料）も残す
        item["lowest_columns"] = [dict(key=row["key"], title=row["title"], low_m2=row.get("low_m2"),
                                       high_m2=row.get("high_m2"), state=row.get("state"),
                                       amount_note=row.get("amount_note"), evidence=row.get("evidence"),
                                       options=[o.get("label") for o in row.get("options") or []],
                                       recommended=row.get("recommended"),
                                       details=(row.get("details") or [])[:4])
                                  for row in data["suspicions"] if row["kind"] == "lowest_columns"]
        item["watch_totals"] = data.get("totals")
        # 前の版の書き方（整数に丸める）なら「約 0〜0㎡」と出た所の数（疑いの見出しの横・合計の 2 行・数えすぎの側の項目）
        totals = data.get("totals") or {}
        item["zero_to_zero_before"] = dict(
            cards=sum(1 for row in data["suspicions"] if row.get("high_m2") is not None and row["high_m2"] < 0.5),
            flagged_line=int(bool(totals.get("count")) and (totals.get("flagged_high_m2") or 0) < 0.5),
            unresolved_line=int(bool(totals.get("unresolved")) and (totals.get("unresolved_high_m2") or 0) < 0.5),
            overcount_items=sum(1 for row in over.get("items") or []
                                if row.get("over_high_m2") is not None and row["over_high_m2"] < 0.5))
        item["approved"] = psql(f"select coalesce(settings->>'status', '') = 'approved' from projects "
                                f"where id = '{pid}'") == "t"
        print("watch", pid[:8], item["drawings"], item["suspicions"], len(tops), len(slabs), len(legends), flush=True)
    record["finished_at_utc"] = now()
    write_private(PRIVATE / f"watch-{state['commit'][:7]}.json", record)
    write_private(PRIVATE / f"watch-full-{state['commit'][:7]}.json", full)
    summary = dict(commit=state["commit"], projects=len(record["projects"]),
                   with_drawings=sum(1 for i in record["projects"].values() if i["drawings"]),
                   errors=sum(1 for i in record["projects"].values() if i["error"]),
                   suspicions=sum(i["suspicions"] for i in record["projects"].values()),
                   beam_tops=sum(len(i["beam_tops"]) for i in record["projects"].values()),
                   beam_tops_by_project={k: [b["key"] for b in i["beam_tops"]] for k, i in record["projects"].items()
                                         if i["beam_tops"]},
                   slab_tops=sum(len(i.get("slab_tops") or []) for i in record["projects"].values()),
                   slab_tops_by_project={k: [s["key"] for s in i["slab_tops"]] for k, i in record["projects"].items()
                                         if i.get("slab_tops")},
                   slab_legend=sum(len(i.get("slab_legend") or []) for i in record["projects"].values()),
                   slab_legend_pages=sum(len(i.get("slab_legend_checks") or []) for i in record["projects"].values()),
                   slab_legend_by_project={k: [s["key"] for s in i["slab_legend"]] for k, i in record["projects"].items()
                                           if i.get("slab_legend")},
                   # 反映 1 回目の表の数（案件ごとの中身は非公開の側）
                   by_kind={kind: sum((i.get("by_kind") or {}).get(kind, 0) for i in record["projects"].values())
                            for kind in sorted({k for i in record["projects"].values() for k in (i.get("by_kind") or {})})},
                   overcount_projects=sum(1 for i in record["projects"].values() if (i.get("overcount") or {}).get("items")),
                   overcount_items=sum((i.get("overcount") or {}).get("items") or 0 for i in record["projects"].values()),
                   approved_projects=sum(1 for i in record["projects"].values() if i.get("approved")))
    # 流した時刻を流すたびに書く（前の流しの記録の時刻のまま、別の版の結果を書かない・2026-11-13 壁打ちの指摘）
    summary.update(started_at_utc=record["started_at_utc"], finished_at_utc=record["finished_at_utc"])
    result = json.loads(RESULT.read_text()) if RESULT.exists() else {}
    result["generated_at_utc"] = record["finished_at_utc"]
    result["watch"] = summary
    RESULT.write_text(json.dumps(result, ensure_ascii=False, indent=1))
    print(json.dumps(summary, ensure_ascii=False, indent=1))


def down():
    state = load_state() if STATE.exists() else {}
    names = [n for n in sh(["docker", "ps", "-a", "--format", "{{.Names}}"]).splitlines() if n in own_names()]
    for name in names:
        subprocess.run(["docker", "rm", "-f", "-v", name], capture_output=True, timeout=180)
    for net in [n for n in sh(["docker", "network", "ls", "--format", "{{.Name}}"]).splitlines() if n == NET]:
        subprocess.run(["docker", "network", "rm", net], capture_output=True, timeout=60)
    left = [n for n in sh(["docker", "ps", "-a", "--format", "{{.Names}}"]).splitlines() if n in own_names()]
    nets = [n for n in sh(["docker", "network", "ls", "--format", "{{.Name}}"]).splitlines() if n == NET]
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
    elif command == "regress" and len(sys.argv) == 4:
        regress(sys.argv[2], sys.argv[3])
    elif command == "watch":
        watch()
    elif command == "down":
        down()
    else:
        print(__doc__)
        sys.exit(2)
