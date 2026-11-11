#!/usr/bin/env python3
"""公開環境の控えの複製で、2 つの版の「確認の状態」と「数量の読み出し」を比べる（2026-11-11・計画の追記 2 の確認 2）。

  python3 gate_diff.py up <控えの .sql.gz>        # 隔離の網（外へ出られない）と DB を作り、控えを復元する
  python3 gate_diff.py snap <名前> <commit>        # その版の API を立て、全案件を GET だけで読み、非公開の場所へ保存
  python3 gate_diff.py compare <名前 A> <名前 B>   # 部材ごと・案件ごとに比べる（repo の結果には件数だけ）
  python3 gate_diff.py down                        # 片付け（fwrr-gate- で始まるものだけ）

確かめること: 版を上げても、既にある案件の部材の「確認済みか・確認できるか・数量を止めるか・確認の指紋」と、
積算の読み出し（部材ごとの数量・状態・合計）が 1 件も変わらないこと。読取確認の扱いを変えた時
（member_evidence_review.py）は、既にある部材の状態が黙って変わっていないかをこれで見る。

作り方は ../2026-11-11-quantity-options/run_realdata_options.py と同じ。
- 公開中のスタック（formwork-*-dev）には触れない。網は --internal でポートを公開しない。
- イメージは compose のラベルの無いもの。ソースは指定の commit を git archive で凍結して読み取り専用で載せる。
- AI のキーは空。トークンは使い捨ての API コンテナの中で合成の鍵で署名し、このプロセスのメモリにだけ置く。
- 読むのは GET だけ。読む前後で、全部の表の行の数と、案件・階・部材の中身の要約が変わっていないことを確かめる。
- 部材ごとの値は顧客のデータなので非公開の場所（PRIVATE・権限 700）にだけ書く。repo の結果は件数だけ。
"""
import collections
import datetime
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
BACKUPS = Path("/home/syou/backups/formwork-cad")
PRIVATE = Path(os.environ.get("FWRR_GATE_DIR") or BACKUPS / "intake-20261111" / "gate-diff")
STATE = PRIVATE / "state.json"
# 結果（件数だけ）の置き場。別の反映の前提として取り直す時は、FWRR_GATE_RESULT で別のファイルへ出す
# （既定のファイルは、確認 2 の反映の道具 deploy_calc_through.py が前提として読む）
RESULT = Path(os.environ.get("FWRR_GATE_RESULT") or HERE / "gate-diff-result.json")
IMAGE = "formwork-cad-backend:constraints-check-20261110"
DB_IMAGE = "postgis/postgis:17-3.5"
REDIS_IMAGE = "redis:7-alpine"
PREFIX = "fwrr-gate-"
NET = PREFIX + "net"
N = {k: PREFIX + k for k in ("db", "redis", "api")}
DB_NAME = "formwork_dev"
PUBLIC = sorted(["formwork-db-dev", "formwork-redis-dev", "formwork-backend-dev", "formwork-celery-dev",
                 "formwork-frontend-dev", "formwork-ngrok-dev"])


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


def psql(sql, timeout=900):
    return sh(["docker", "exec", "-i", N["db"], "psql", "-X", "-q", "-U", "postgres", "-d", DB_NAME, "-At",
               "-v", "ON_ERROR_STOP=1", "-f", "-"], stdin=sql, timeout=timeout)


def write_private(path, data):
    PRIVATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    PRIVATE.chmod(0o700)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    path.chmod(0o600)


def load_state():
    return json.loads(STATE.read_text())


def content_digest():
    """読む前後で変わっていないことを確かめるための要約（全部の表の行の数と、案件・階・部材の中身）。"""
    tables = psql("select tablename from pg_tables where schemaname = 'public' order by 1").splitlines()
    counts = {t: int(psql(f'select count(*) from "{t}"')) for t in tables}
    # DB の移行で足した列（members.side_class・bottom_class。確認 3）は、中身の要約から外す
    # （列が増えただけで「データが変わった」としない。値が入れば下の件数で分かる）
    hashes = {}
    for t in ("projects", "floors", "members"):
        columns = psql("select string_agg(format('coalesce(%I::text, ''~'')', column_name), ', ' order by ordinal_position) "
                       f"from information_schema.columns where table_schema = 'public' and table_name = '{t}' "
                       "and column_name not in ('side_class', 'bottom_class')")
        hashes[t] = psql(f"select md5(coalesce(string_agg(md5(concat_ws('|', {columns})), '' order by id::text), '')) from {t}")
    return {"row_counts": counts, "content_md5": hashes}


def up(dump):
    dump = Path(dump).resolve()
    assert dump.is_file() and BACKUPS in dump.parents and dump.name.endswith(".sql.gz"), dump
    assert not STATE.exists(), f"already set up ({STATE})"
    existing = sh(["docker", "ps", "-a", "--format", "{{.Names}}"]).splitlines()
    assert not [n for n in existing if n.startswith(PREFIX)], f"{PREFIX} containers already exist"
    assert not [n for n in sh(["docker", "network", "ls", "--format", "{{.Name}}"]).splitlines()
                if n.startswith(PREFIX)], f"{PREFIX} network already exists"
    PRIVATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    PRIVATE.chmod(0o700)
    state = dict(started_at_utc=now(), dump=str(dump), dump_sha256=hashlib.sha256(dump.read_bytes()).hexdigest(),
                 public_before=public_state(), image_ids={}, snaps={})
    for tag in (IMAGE, DB_IMAGE, REDIS_IMAGE):
        labels = json.loads(sh(["docker", "image", "inspect", tag, "--format", "{{json .Config}}"])).get("Labels") or {}
        assert "com.docker.compose.project" not in labels, f"{tag} carries a compose label"
        state["image_ids"][tag] = sh(["docker", "image", "inspect", tag, "--format", "{{.Id}}"])
    public_ids = {sh(["docker", "inspect", "-f", "{{.Image}}", n]) for n in PUBLIC}
    assert not ({state["image_ids"][DB_IMAGE], state["image_ids"][REDIS_IMAGE]} & public_ids), "public image reused"
    write_private(STATE, state)

    sh(["docker", "network", "create", "--internal", NET])
    assert sh(["docker", "network", "inspect", NET, "--format", "{{.Internal}}"]) == "true"
    sh(["docker", "run", "-d", "--pull", "never", "--name", N["db"], "--network", NET, "--cpus", "2", "--shm-size", "256m",
        "-e", "POSTGRES_USER=postgres", "-e", "POSTGRES_PASSWORD=synthetic-only", "-e", "POSTGRES_DB=postgres", DB_IMAGE])
    guard()
    sh(["docker", "run", "-d", "--pull", "never", "--name", N["redis"], "--network", NET,
        REDIS_IMAGE, "redis-server", "--save", "", "--appendonly", "no"])
    guard()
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
    unzip = subprocess.Popen(["gzip", "-dc", str(dump)], stdout=subprocess.PIPE)
    restore = subprocess.run(["docker", "exec", "-i", N["db"], "psql", "-X", "-U", "postgres", "-d", DB_NAME, "-q",
                              "-v", "ON_ERROR_STOP=1"], stdin=unzip.stdout, capture_output=True, timeout=1800)
    unzip.stdout.close()
    assert unzip.wait(timeout=60) == 0
    assert restore.returncode == 0, restore.stderr.decode("utf-8", "replace")[-800:]
    state["restore_seconds"] = round(time.monotonic() - started, 1)
    # 使える利用者のいない組織の案件も読めるように、複製の中にだけ合成の利用者を足す（比べる前に 1 回。
    # パスワードは通らない文字列で、ログインには使えない。トークンは snap が合成の鍵で作る）
    lonely = psql("select distinct p.organization_id::text from projects p where p.organization_id is not null "
                  "and not exists (select 1 from users u where u.organization_id = p.organization_id and u.is_active "
                  "and u.role in ('owner','admin','member')) order by 1").splitlines()
    for org in lonely:
        psql("insert into users (id, organization_id, email, hashed_password, role, is_active) values "
             f"(gen_random_uuid(), '{org}', 'synthetic-' || substr(md5(random()::text), 1, 8) || '@example.invalid', "
             "'synthetic-not-a-hash', 'owner', true)")
    state["synthetic_users_added_for_organizations"] = len(lonely)
    state["projects_without_organization"] = int(psql("select count(*) from projects where organization_id is null"))
    state["alembic_restored"] = psql("select version_num from alembic_version")
    state["projects"] = int(psql("select count(*) from projects"))
    state["members"] = int(psql("select count(*) from members"))
    state["ports"] = {name: sh(["docker", "inspect", "-f", "{{json .HostConfig.PortBindings}}", name])
                      for name in (N["db"], N["redis"])}
    state["up_finished_at_utc"] = now()
    write_private(STATE, state)
    print(json.dumps({k: v for k, v in state.items() if k not in ("public_before", "snaps")}, ensure_ascii=False, indent=1))


def api_args(src):
    args = ["docker", "run", "--pull", "never", "--network", NET, "--cpus", "2",
            "--user", f"{os.getuid()}:{os.getgid()}", "--read-only", "--tmpfs", "/tmp",
            "--mount", f"type=bind,source={src},target=/app,readonly",
            "--tmpfs", f"/app/uploads:uid={os.getuid()},gid={os.getgid()},mode=700", "-w", "/app"]
    for item in [f"DATABASE_URL=postgresql://postgres:synthetic-only@{N['db']}:5432/{DB_NAME}",
                 f"REDIS_URL=redis://{N['redis']}:6379/0", "DEBUG=true", "CORS_ORIGINS=http://localhost:3800",
                 "JWT_SECRET_KEY=synthetic-gate-diff-only-not-a-secret", "ACCESS_TOKEN_EXPIRE_MINUTES=600",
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


# 既にいる利用者の名義のトークンを、合成の鍵で作る（この隔離の API でしか通らない）。DB へは書かない
TOKEN_CODE = r'''
import asyncio, json
from uuid import UUID
from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from src.config import settings
from src.core.security import create_access_token
from src.db.models import User
ORDER = {"owner": 0, "admin": 1, "member": 2}
async def main(org_ids):
    engine = create_async_engine(settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://"))
    out = {"tokens": {}, "ai_keys_empty": not any(getattr(settings, n, None) for n in ("ANTHROPIC_API_KEY", "GEMINI_API_KEY", "OPENAI_API_KEY"))}
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        for org_id in org_ids:
            users = [u for u in (await db.scalars(select(User).where(
                User.organization_id == UUID(org_id), User.is_active))).all() if u.role in ORDER]
            users.sort(key=lambda u: ORDER[u.role])
            out["tokens"][org_id] = create_access_token(users[0].id, UUID(org_id), users[0].role) if users else None
    await engine.dispose()
    print(json.dumps(out))
asyncio.run(main(ORG_IDS))
'''


def get(url, token, path, timeout=600):
    req = request.Request(url + path, method="GET", headers={"Cookie": "access_token=" + token})
    try:
        with request.urlopen(req, timeout=timeout) as response:
            return response.status, json.loads(response.read())
    except error.HTTPError as exc:
        return exc.code, None
    except Exception as exc:  # noqa: BLE001
        return 0, f"{type(exc).__name__}: {exc}"


def digest(value):
    return hashlib.md5(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def member_state(member):
    status = member.get("input_status") or {}
    review = status.get("evidence_review") or {}
    ai = member.get("ai_extracted") or {}
    mode = ((ai.get("reading_observation") or {}).get("source") or {}).get("mode") if isinstance(ai, dict) else None
    return {
        "type": member.get("type"), "mode": mode if ai else "manual",
        "deleted": bool(member.get("is_deleted")), "locked": bool(member.get("is_locked")),
        "confirmed": status.get("is_confirmed"), "can_confirm": status.get("can_confirm"),
        "blocking": status.get("quantity_blocking"), "required": status.get("confirmation_required"),
        "missing": status.get("missing_fields") or [], "fingerprint": status.get("input_fingerprint"),
        "pending": review.get("pending_count"),
        "evidence": sorted([str(i.get("code")), i.get("resolution_kind"), bool(i.get("resolved")), i.get("state")]
                           for i in review.get("issues") or []),
        "issues": status.get("issues") or [],
        # 版で増えた項目（面ごとの区分・確認 3）は、ほかの項目の要約から外して、別に値を持つ
        "rest": digest({k: v for k, v in member.items() if k not in ("input_status", "side_class", "bottom_class")}),
        "face_classes": [member.get("side_class"), member.get("bottom_class")],
    }


def snap(label, commit):
    assert label.isalnum(), label
    state = load_state()
    full = sh(["git", "-C", str(WORKTREE), "rev-parse", f"{commit}^{{commit}}"])
    subprocess.run(["docker", "rm", "-f", N["api"]], capture_output=True)
    src = PRIVATE / f"src-{label}"
    if src.exists():
        shutil.rmtree(src)
    src.mkdir(mode=0o700)
    archive = subprocess.run(["git", "-C", str(WORKTREE), "archive", full, "backend"], capture_output=True, check=True)
    subprocess.run(["tar", "-x", "-C", str(src)], input=archive.stdout, check=True)
    (src / "backend" / "uploads").mkdir(exist_ok=True)
    before = content_digest()
    record = dict(label=label, commit=full, started_at_utc=now(), before=before)
    started = time.monotonic()
    try:
        sh(api_args(src / "backend") + ["-d", "--name", N["api"], IMAGE,
                                        "uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000"], timeout=120)
        guard()
        url = wait_health()
        # その版の API の起動で DB の移行が走ることがある（確認 3 は列を 2 つ足す）。版を記録する。
        # 移行で既存の値が変わっていないことは、読む前後の中身の要約（content_digest）で確かめる
        record["alembic_after_start"] = psql("select version_num from alembic_version")
        record["migrated"] = record["alembic_after_start"] != state["alembic_restored"]
        rows = [line.split("|") for line in psql(
            "select id::text || '|' || coalesce(organization_id::text, '') from projects order by 1").splitlines()]
        org_ids = sorted({org for _, org in rows if org})
        minted = json.loads(sh(["docker", "exec", "-i", N["api"], "python", "-"],
                               stdin=f"ORG_IDS = {org_ids!r}\n" + TOKEN_CODE, timeout=120).splitlines()[-1])
        assert minted["ai_keys_empty"], "AI のキーが空でない"
        projects, skipped = {}, []
        for pid, org in rows:
            token = minted["tokens"].get(org)
            if not token:
                skipped.append({"project": pid, "reason": "no_active_user"})
                continue
            entry = {"statuses": {}}
            code, body = get(url, token, f"/api/projects/{pid}")
            entry["statuses"]["project"] = code
            if code == 200:
                members = {}
                for floor in body.get("floors") or []:
                    for member in floor.get("members") or []:
                        members[member["id"]] = member_state(member)
                entry["members"] = members
                entry["project_rest"] = digest({k: v for k, v in body.items() if k != "floors"})
                entry["floors_rest"] = digest([{k: v for k, v in floor.items() if k != "members"}
                                               for floor in body.get("floors") or []])
            code, body = get(url, token, f"/api/projects/{pid}/calculation")
            entry["statuses"]["calculation"] = code
            if code == 200:
                details = {}
                for index, detail in enumerate(body.get("details") or []):
                    key = str(detail.get("member_id") or detail.get("id") or index)
                    details[key] = {"status": detail.get("calculation_status"), "area": detail.get("formwork_area"),
                                    "volume": detail.get("concrete_volume"), "source": detail.get("area_source"),
                                    "all": digest(detail)}
                entry["details"] = details
                entry["totals"] = {k: body.get(k) for k in ("total_formwork_area", "total_concrete_volume", "completion")}
                entry["calculation_rest"] = digest({k: v for k, v in body.items() if k != "details"})
            code, body = get(url, token, f"/api/projects/{pid}/readiness")
            entry["statuses"]["readiness"] = code
            if code == 200:
                entry["readiness"] = [[item.get("level"), item.get("label_ja")] for item in body.get("items") or []]
            projects[pid] = entry
        record.update(projects=projects, skipped=skipped)
    finally:
        subprocess.run(["docker", "rm", "-f", "-v", N["api"]], capture_output=True, timeout=180)
        shutil.rmtree(src, ignore_errors=True)
    after = content_digest()
    record.update(after=after, data_unchanged=before == after, seconds=round(time.monotonic() - started, 1),
                  finished_at_utc=now())
    write_private(PRIVATE / f"snap-{label}.json", record)
    state["snaps"][label] = {"commit": full, "data_unchanged": record["data_unchanged"], "seconds": record["seconds"],
                             "alembic": record.get("alembic_after_start"), "migrated": record.get("migrated"),
                             "projects": len(record.get("projects") or {}), "skipped": len(record.get("skipped") or [])}
    write_private(STATE, state)
    print(json.dumps({"label": label, "commit": full[:7], **state["snaps"][label],
                      "members": sum(len(p.get("members") or {}) for p in (record.get("projects") or {}).values()),
                      "statuses": dict(collections.Counter(
                          f"{name}:{code}" for p in (record.get("projects") or {}).values()
                          for name, code in p["statuses"].items()))}, ensure_ascii=False))


# 数量が出るかどうかを決める項目。版を上げた時に、どの部材でも変わってはいけない
GATE_KEYS = ("deleted", "locked", "confirmed", "can_confirm", "blocking", "required", "missing", "fingerprint")
# 未解決の項目の中身（どの項目が・どの確かめ方で・解決済みか）。読取確認の扱いを変えた版では、
# 符号の一覧を使う読取で読んだ部材（mode = label）だけ、確かめ方が変わる（それ以外は変わってはいけない）
STATE_KEYS = GATE_KEYS + ("pending", "evidence")


def compare(label_a, label_b):
    state = load_state()
    a = json.loads((PRIVATE / f"snap-{label_a}.json").read_text())
    b = json.loads((PRIVATE / f"snap-{label_b}.json").read_text())
    out = dict(compared_at_utc=now(), dump_sha256=state["dump_sha256"],
               a={"label": label_a, "commit": a["commit"], "alembic": a.get("alembic_after_start")},
               b={"label": label_b, "commit": b["commit"], "alembic": b.get("alembic_after_start")},
               data_unchanged_while_reading=bool(a["data_unchanged"] and b["data_unchanged"]),
               same_data_for_both=a["before"] == b["before"] == a["after"] == b["after"],
               projects=len(a["projects"]), projects_only_in_one=len(set(a["projects"]) ^ set(b["projects"])))
    members = state_changed = gate_changed = text_only = rest_changed = with_classes = 0
    fields, transitions, by_mode = collections.Counter(), collections.Counter(), collections.Counter()
    changed_by_mode = collections.Counter()
    http_changed = details_total = details_changed = totals_changed = calc_rest_changed = 0
    readiness_changed = project_rest_changed = floors_rest_changed = 0
    private_rows = []
    for pid in sorted(set(a["projects"]) & set(b["projects"])):
        pa, pb = a["projects"][pid], b["projects"][pid]
        http_changed += pa["statuses"] != pb["statuses"]
        ma, mb = pa.get("members") or {}, pb.get("members") or {}
        for mid in sorted(set(ma) | set(mb)):
            members += 1
            x, y = ma.get(mid), mb.get(mid)
            if x is None or y is None:
                state_changed += 1
                gate_changed += 1
                fields["only_in_one"] += 1
                continue
            by_mode[str(x["mode"])] += 1
            changed = [key for key in STATE_KEYS if x[key] != y[key]]
            if changed:
                state_changed += 1
                gate_changed += any(key in GATE_KEYS for key in changed)
                changed_by_mode[str(x["mode"])] += 1
                fields.update(changed)
                for key in ("confirmed", "can_confirm", "blocking"):
                    if x[key] != y[key]:
                        transitions[f"{key}:{x[key]}→{y[key]}|{x['mode']}"] += 1
                private_rows.append({"project": pid, "member": mid, "type": x["type"], "mode": x["mode"],
                                     "changed": changed, "a": {k: x[k] for k in changed}, "b": {k: y[k] for k in changed}})
            elif x["issues"] != y["issues"]:
                text_only += 1
            rest_changed += x["rest"] != y["rest"]
            with_classes += any(y.get("face_classes") or [])
        da, db = pa.get("details") or {}, pb.get("details") or {}
        for key in sorted(set(da) | set(db)):
            details_total += 1
            if da.get(key) != db.get(key):
                details_changed += 1
                private_rows.append({"project": pid, "detail": key, "a": da.get(key), "b": db.get(key)})
        totals_changed += pa.get("totals") != pb.get("totals")
        calc_rest_changed += pa.get("calculation_rest") != pb.get("calculation_rest")
        readiness_changed += pa.get("readiness") != pb.get("readiness")
        project_rest_changed += pa.get("project_rest") != pb.get("project_rest")
        floors_rest_changed += pa.get("floors_rest") != pb.get("floors_rest")
    out.update(
        members=members, members_by_reading_mode=dict(by_mode),
        member_gate_changed=gate_changed,
        member_state_changed=state_changed, member_state_changed_fields=dict(fields),
        member_state_changed_by_reading_mode=dict(changed_by_mode),
        member_state_transitions=dict(transitions),
        member_issue_text_only_changed=text_only, member_other_fields_changed=rest_changed,
        members_with_face_classes_in_b=with_classes,
        calculation_details=details_total, calculation_details_changed=details_changed,
        calculation_totals_changed_projects=totals_changed, calculation_other_fields_changed_projects=calc_rest_changed,
        readiness_changed_projects=readiness_changed, project_fields_changed_projects=project_rest_changed,
        floor_fields_changed_projects=floors_rest_changed, http_status_changed_projects=http_changed,
        skipped_projects=len(a.get("skipped") or []))
    write_private(PRIVATE / f"compare-{label_a}-{label_b}.json", {"summary": out, "rows": private_rows})
    RESULT.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n")
    print(json.dumps(out, ensure_ascii=False, indent=1))


def down():
    state = load_state() if STATE.exists() else {}
    for name in [n for n in sh(["docker", "ps", "-a", "--format", "{{.Names}}"]).splitlines() if n.startswith(PREFIX)]:
        subprocess.run(["docker", "rm", "-f", "-v", name], capture_output=True, timeout=180)
    for net in [n for n in sh(["docker", "network", "ls", "--format", "{{.Name}}"]).splitlines() if n.startswith(PREFIX)]:
        subprocess.run(["docker", "network", "rm", net], capture_output=True, timeout=60)
    for src in PRIVATE.glob("src-*"):
        shutil.rmtree(src, ignore_errors=True)
    after = dict(
        containers_left=[n for n in sh(["docker", "ps", "-a", "--format", "{{.Names}}"]).splitlines() if n.startswith(PREFIX)],
        networks_left=[n for n in sh(["docker", "network", "ls", "--format", "{{.Name}}"]).splitlines() if n.startswith(PREFIX)],
        compose_is_public_six=compose_members() == PUBLIC,
        public_unchanged=(state.get("public_before") == public_state()) if state else None,
        sources_removed=not list(PRIVATE.glob("src-*")), finished_at_utc=now())
    if state:
        state["down"] = after
        write_private(PRIVATE / "state-finished.json", state)
        STATE.unlink()
        if RESULT.exists():
            result = json.loads(RESULT.read_text())
            result["cleanup"] = after
            RESULT.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n")
    print(json.dumps(after, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command == "up" and len(sys.argv) == 3:
        up(sys.argv[2])
    elif command == "snap" and len(sys.argv) == 4:
        snap(sys.argv[2], sys.argv[3])
    elif command == "compare" and len(sys.argv) == 4:
        compare(sys.argv[2], sys.argv[3])
    elif command == "down":
        down()
    else:
        sys.exit(__doc__)
