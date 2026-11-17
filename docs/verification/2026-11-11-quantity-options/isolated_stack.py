#!/usr/bin/env python3
"""数量の選択肢（2026-11-11 計画）の照合に使う、使い捨ての隔離環境。

  python3 isolated_stack.py up <commit> [--port 8831] [--record <json>]
  python3 isolated_stack.py status
  python3 isolated_stack.py down [--record <json>]

up でしていること:
  1. `git -C <worktree> archive <commit> backend` をスクラッチに展開して凍結する。
     編集中の worktree はマウントしない（別の担当者が backend/ を書き換えているため）。
  2. 空の PostGIS（postgis/postgis:17-3.5）と Redis（redis:7-alpine）を内部ネットワーク（外へ出られない）で起動する。
     公開中の db・redis のイメージ ID からは作らない（compose のラベルが焼き込まれていて公開側と取り違えるため）。
  3. API を formwork-cad-backend:constraints-check-20261110 で起動する。凍結したソースを /app に読み取り専用で
     マウントし、イメージの entrypoint が空の DB を初期化する（PostGIS 拡張 → alembic upgrade head）。
     公開するのは API の 127.0.0.1:<port> だけ。
  4. 処理担当を compose と同じコマンド（celery -A src.celery_app:celery_app worker --loglevel=info --concurrency=2）で起動する。
  5. 合成の組織 1 件と所有者 1 名を作り（docs/verification/2026-11-05-product-audit/scripts/seed_users.py と同じ形）、
     HTTP でログインできることを確かめる。パスワードは毎回ランダムに作り、状態ディレクトリの
     credentials.json（権限 600）にだけ置く。リポジトリには書かない。

名前はすべて fwqo-stack-<8 桁>-… 。down が消すのはこの up が作った名前だけ（同じ fwqo- で始まる
別の担当者のコンテナ・ネットワークには触らない）。formwork-*-dev・fwfix-* などほかのコンテナは読むだけで、
up の前と down の後で状態が変わっていないことを記録する。

AI のキーは空、LOCAL_TRIAL_LIVE_ENABLED=false、JWT の鍵と DB のパスワードは毎回ランダムな合成値。
状態ディレクトリは環境変数 FWQO_STATE_DIR（無ければ ~/.cache/formwork-cad-fwqo）。
"""
import argparse
import datetime
import hashlib
import http.cookiejar
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import time
from urllib import error, request

HERE = Path(__file__).resolve().parent
DEFAULT_WORKTREE = HERE.parents[2]
IMAGE = "formwork-cad-backend:constraints-check-20261110"
DB_IMAGE = "postgis/postgis:17-3.5"
REDIS_IMAGE = "redis:7-alpine"
DB_NAME = "formwork_qo"
NAME_PREFIX = "fwqo-stack-"
PORT_RANGE = range(8831, 8840)  # 照合スクリプトが送ってよい先と同じ範囲
PUBLIC = ["formwork-db-dev", "formwork-redis-dev", "formwork-backend-dev", "formwork-celery-dev",
          "formwork-frontend-dev", "formwork-ngrok-dev"]
ORG_SLUG = "fwqo-oracle"
ACCOUNT = "owner-qo@fwqo-oracle.example.com"  # 合成アカウント（この使い捨て環境の中にだけある）
WORKER_COMMAND = ["celery", "-A", "src.celery_app:celery_app", "worker", "--loglevel=info", "--concurrency=2"]


def state_dir():
    return Path(os.environ.get("FWQO_STATE_DIR") or Path.home() / ".cache" / "formwork-cad-fwqo")


def state_path():
    return state_dir() / "state.json"


def credentials_path():
    return state_dir() / "credentials.json"


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def sh(args, check=True, timeout=300, stdin=None):
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout, input=stdin)
    if check and result.returncode:
        raise RuntimeError(f"command failed ({result.returncode}): {' '.join(args[:6])} ... {result.stderr[-1500:]}")
    return result.stdout.strip()


def write_private(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.parent.chmod(0o700)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    tmp.chmod(0o600)
    tmp.replace(path)


def save_state(state):
    write_private(state_path(), state)


def load_state():
    return json.loads(state_path().read_text()) if state_path().exists() else None


# ---------------------------------------------------------------- 周りのコンテナ（読むだけ）
def container_rows():
    """全コンテナの名前・状態・起動時刻・イメージ・再起動回数。自分のものは除く"""
    names = [n for n in sh(["docker", "ps", "-a", "--format", "{{.Names}}"]).splitlines() if n]
    rows = {}
    for name in names:
        if name.startswith(NAME_PREFIX):
            continue
        out = subprocess.run(["docker", "inspect", "-f",
                              "{{.State.Status}} {{.State.StartedAt}} {{.Image}} {{.RestartCount}}", name],
                             capture_output=True, text=True)
        if out.returncode == 0:
            rows[name] = out.stdout.strip()
    return rows


def compose_members():
    return sorted(sh(["docker", "ps", "-a", "--filter", "label=com.docker.compose.project=formwork-cad",
                      "--format", "{{.Names}}"]).split())


def own_resources(stack_id=None):
    """この up が作ったもの（stack_id が無い時は fwqo-stack- で始まるもの全部）"""
    prefix = f"{NAME_PREFIX}{stack_id}-" if stack_id else NAME_PREFIX
    names = [n for n in sh(["docker", "ps", "-a", "--format", "{{.Names}}"]).splitlines() if n.startswith(prefix)]
    nets = [n for n in sh(["docker", "network", "ls", "--format", "{{.Name}}"]).splitlines() if n.startswith(prefix)]
    return names, nets


def check_labels(state, name):
    """自分のコンテナに compose のラベルが無く、公開側の compose の顔ぶれが変わっていないこと"""
    labels = json.loads(sh(["docker", "inspect", "-f", "{{json .Config.Labels}}", name])) or {}
    compose = sorted(k for k in labels if k.startswith("com.docker.compose."))
    members = compose_members()
    ok = not compose and members == state["compose_members_before"]
    state.setdefault("label_checks", []).append({"container": name, "ok": ok})
    if not ok:
        raise RuntimeError(f"compose のラベルまたは顔ぶれが変わりました: {name} {compose} {members}")


def port_is_free(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(1)
        return probe.connect_ex(("127.0.0.1", port)) != 0


# ---------------------------------------------------------------- up
def env_list(state):
    n = state["names"]
    secret = state["_secrets"]
    return [f"DATABASE_URL=postgresql://postgres:{secret['db_password']}@{n['db']}:5432/{DB_NAME}",
            f"REDIS_URL=redis://{n['redis']}:6379/0", "DEBUG=true", "CORS_ORIGINS=http://localhost:3800",
            f"JWT_SECRET_KEY={secret['jwt']}", "ACCESS_TOKEN_EXPIRE_MINUTES=240",
            "AI_PROVIDER=anthropic", "ANTHROPIC_API_KEY=", "GEMINI_API_KEY=", "OPENAI_API_KEY=", "SENTRY_DSN=",
            "LOCAL_TRIAL_LIVE_ENABLED=false", "LOCAL_TRIAL_ENV_ORGANIZATION_ID=",
            "PYTHONDONTWRITEBYTECODE=1", "HOME=/tmp"]


def app_args(state, cpus):
    # 図面の置き場は API と処理担当で共有する（公開環境の compose と同じ。2026-11-12 見張りの段 2: API が保管した図面を
    # 処理担当が読む）。作業場所の中に作り、片付け（down）で作業場所ごと消す
    uploads = Path(state["work"]) / "uploads"
    uploads.mkdir(mode=0o700, exist_ok=True)
    args = ["--pull", "never", "--cpus", cpus, "--user", f"{os.getuid()}:{os.getgid()}", "--read-only",
            "--tmpfs", "/tmp",
            "--mount", f"type=bind,source={state['frozen']},target=/app,readonly",
            "--mount", f"type=bind,source={uploads},target=/app/uploads", "-w", "/app"]
    for item in env_list(state):
        args += ["-e", item]
    return args


def source_digest(folder):
    paths = sorted(p for p in folder.rglob("*") if p.is_file())
    digest = hashlib.sha256()
    for p in paths:
        digest.update(str(p.relative_to(folder)).encode() + b"\0" + hashlib.sha256(p.read_bytes()).digest())
    return len(paths), digest.hexdigest()


SEED_CODE = r'''
import json, os, uuid
import psycopg2
from src.core.security import get_password_hash
p = json.loads(PAYLOAD)
conn = psycopg2.connect(os.environ["DATABASE_URL"])
cur = conn.cursor()
cur.execute("select current_database()")
database = cur.fetchone()[0]
assert database == p["db"], database
cur.execute("select (select count(*) from organizations), (select count(*) from users), (select count(*) from projects)")
orgs, users, projects = cur.fetchone()
assert (orgs, users, projects) == (0, 0, 0), ("not empty", orgs, users, projects)
org_id = str(uuid.uuid4())
cur.execute("insert into organizations (id, name, slug, is_active) values (%s,%s,%s,true)",
            (org_id, p["org_name"], p["slug"]))
cur.execute("insert into users (id, organization_id, email, hashed_password, role, full_name, is_active) "
            "values (%s,%s,%s,%s,%s,%s,true)",
            (str(uuid.uuid4()), org_id, p["email"], get_password_hash(p["password"]), "owner", p["full_name"]))
conn.commit()
cur.execute("select (select count(*) from organizations), (select count(*) from users)")
print(json.dumps({"database": database, "empty_before_seed": True, "organizations_users_after": list(cur.fetchone())}))
'''


def login_check(base, email, password):
    """合成アカウントでログインし（Cookie）、認証の要る一覧を読めることまで確かめる。トークンは保存しない"""
    opener = request.build_opener(request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    headers = {"Content-Type": "application/json", "X-Forwarded-For": "198.51.100.74"}
    results = {}
    for label, method, path, body in (("login", "POST", "/api/auth/login", {"email": email, "password": password}),
                                      ("projects", "GET", "/api/projects", None)):
        req = request.Request(base + path, data=json.dumps(body).encode() if body is not None else None,
                              method=method, headers=headers)
        try:
            with opener.open(req, timeout=30) as res:
                payload = json.loads(res.read() or b"null")
                results[label] = {"status": res.status,
                                  "ok": payload.get("status") == "success" if label == "login"
                                  else payload.get("total") == 0}
        except error.HTTPError as err:
            results[label] = {"status": err.code, "ok": False, "body": err.read()[:200].decode("utf-8", "replace")}
    return results


def wait_health(state):
    url = state["base"] + "/api/health"
    for _ in range(300):
        try:
            with request.urlopen(url, timeout=2) as res:
                if res.status == 200:
                    return True
        except (OSError, error.URLError):
            pass
        if sh(["docker", "inspect", "-f", "{{.State.Running}}", state["names"]["api"]]) != "true":
            logs = subprocess.run(["docker", "logs", "--tail", "40", state["names"]["api"]], capture_output=True, text=True)
            raise RuntimeError("API が起動中に止まりました: " + (logs.stdout + logs.stderr)[-2000:])
        time.sleep(1)
    raise RuntimeError("API が時間内に応答しませんでした")


def published_ports(name):
    ports = json.loads(sh(["docker", "inspect", "-f", "{{json .NetworkSettings.Ports}}", name])) or {}
    return {key: [f"{b.get('HostIp')}:{b.get('HostPort')}" for b in (value or [])] for key, value in ports.items()}


def up(commit, port, worktree, record, working_copy=False):
    if state_path().exists():
        raise SystemExit(f"状態ファイルがあります。先に down してください: {state_path()}")
    if port not in PORT_RANGE:
        raise SystemExit(f"公開ポートは {PORT_RANGE.start}〜{PORT_RANGE.stop - 1} だけにしています: {port}")
    if not port_is_free(port):
        raise SystemExit(f"127.0.0.1:{port} は使用中です")
    full = sh(["git", "-C", str(worktree), "rev-parse", "--verify", f"{commit}^{{commit}}"])
    stack_id = secrets.token_hex(4)
    prefix = f"{NAME_PREFIX}{stack_id}"
    work = state_dir() / f"work-{stack_id}"
    state = {
        "stack_id": stack_id, "started_at_utc": now(), "worktree": str(worktree),
        "commit": full, "backend_tree": sh(["git", "-C", str(worktree), "rev-parse", f"{full}:backend"]),
        "working_copy": working_copy,
        "names": {key: f"{prefix}-{key}" for key in ("db", "redis", "api", "worker")},
        "networks": {"internal": f"{prefix}-int", "published": f"{prefix}-pub"},
        "port": port, "base": f"http://127.0.0.1:{port}", "work": str(work), "frozen": str(work / "backend"),
        "image_tags": {"backend": IMAGE, "db": DB_IMAGE, "redis": REDIS_IMAGE},
        "others_before": container_rows(), "compose_members_before": compose_members(),
        "_secrets": {"db_password": secrets.token_hex(16), "jwt": secrets.token_hex(32)},
    }
    save_state(state)  # 途中で失敗しても down で片付けられるよう、何か作る前に書く

    # イメージ: タグの ID、compose のラベルが無いこと、公開中の db・redis と別のイメージであること
    state["image_ids"] = {}
    for key, tag in state["image_tags"].items():
        state["image_ids"][key] = sh(["docker", "image", "inspect", tag, "--format", "{{.Id}}"])
        labels = json.loads(sh(["docker", "image", "inspect", tag, "--format", "{{json .Config.Labels}}"])) or {}
        if any(k.startswith("com.docker.compose.") for k in labels):
            raise RuntimeError(f"{tag} に compose のラベルがあります")
    state["public_image_ids"] = {name: sh(["docker", "inspect", "-f", "{{.Image}}", name])
                                 for name in ("formwork-db-dev", "formwork-redis-dev")}
    if {state["image_ids"]["db"], state["image_ids"]["redis"]} & set(state["public_image_ids"].values()):
        raise RuntimeError("公開中の db・redis と同じイメージは使いません")

    # ソースの凍結（git archive → 展開）
    work.mkdir(parents=True)
    work.chmod(0o700)
    archive = subprocess.Popen(["git", "-C", str(worktree), "archive", "--format=tar", full, "backend"],
                               stdout=subprocess.PIPE)
    untar = subprocess.run(["tar", "-x", "-C", str(work)], stdin=archive.stdout, capture_output=True)
    archive.stdout.close()
    if archive.wait(timeout=120) or untar.returncode:
        raise RuntimeError(f"git archive の展開に失敗しました: {untar.stderr[-500:]}")
    frozen = Path(state["frozen"])
    if working_copy:
        # 未コミットの候補も、起動前に固定して検証する。顧客原本・秘密・キャッシュは持ち込まない。
        # commit は比較の基点として残し、実際に実行した内容は frozen_sha256 で識別する。
        shutil.rmtree(frozen)
        shutil.copytree(worktree / "backend", frozen,
                        ignore=shutil.ignore_patterns(".env*", "uploads", "__pycache__", "*.pyc", ".pytest_cache"))
    (frozen / "uploads").mkdir(exist_ok=True)
    state["frozen_files"], state["frozen_sha256"] = source_digest(frozen)
    state["frozen_entrypoint_executable"] = os.access(frozen / "entrypoint.sh", os.X_OK)
    save_state(state)

    n, nets = state["names"], state["networks"]
    sh(["docker", "network", "create", "--internal", nets["internal"]])
    sh(["docker", "network", "create", nets["published"]])
    state["internal_network_is_internal"] = sh(
        ["docker", "network", "inspect", nets["internal"], "--format", "{{.Internal}}"]) == "true"
    if not state["internal_network_is_internal"]:
        raise RuntimeError("内部ネットワークが internal になっていません")
    save_state(state)

    sh(["docker", "run", "-d", "--pull", "never", "--name", n["db"], "--network", nets["internal"], "--cpus", "2",
        "--shm-size", "256m", "-e", "POSTGRES_USER=postgres", "-e", f"POSTGRES_PASSWORD={state['_secrets']['db_password']}",
        "-e", "POSTGRES_DB=postgres", DB_IMAGE])
    check_labels(state, n["db"])
    sh(["docker", "run", "-d", "--pull", "never", "--name", n["redis"], "--network", nets["internal"], "--cpus", "1",
        REDIS_IMAGE, "redis-server", "--save", "", "--appendonly", "no"])
    check_labels(state, n["redis"])
    save_state(state)
    for _ in range(120):
        ok = subprocess.run(["docker", "exec", n["db"], "psql", "-U", "postgres", "-d", "postgres", "-h", "127.0.0.1",
                             "-Atc", "select 1"], capture_output=True)
        if ok.returncode == 0:
            break
        time.sleep(1)
    else:
        raise RuntimeError("DB が時間内に起動しませんでした")
    time.sleep(2)
    sh(["docker", "exec", n["db"], "createdb", "-U", "postgres", "-T", "template0", DB_NAME])
    state["tables_before_entrypoint"] = int(sh(["docker", "exec", n["db"], "psql", "-U", "postgres", "-d", DB_NAME, "-Atc",
                                                "select count(*) from information_schema.tables where table_schema='public'"]))

    # API: 公開用ネットワークで作り、内部ネットワークにもつないでから起動する
    sh(["docker", "create", "--name", n["api"], "--network", nets["published"], "-p", f"127.0.0.1:{port}:8000"]
       + app_args(state, "1") + [IMAGE, "uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000"])
    sh(["docker", "network", "connect", nets["internal"], n["api"]])
    sh(["docker", "start", n["api"]])
    check_labels(state, n["api"])
    save_state(state)
    wait_health(state)
    psql = ["docker", "exec", n["db"], "psql", "-U", "postgres", "-d", DB_NAME, "-Atc"]
    state["alembic_after_entrypoint"] = sh(psql + ["select version_num from alembic_version"])
    state["alembic_heads_in_source"] = sh(["docker", "exec", n["api"], "alembic", "heads"], timeout=120)
    state["alembic_at_head"] = state["alembic_after_entrypoint"] in state["alembic_heads_in_source"].split()
    state["tables_after_entrypoint"] = int(sh(psql + [
        "select count(*) from information_schema.tables where table_schema='public'"]))
    state["postgis_full_version"] = sh(psql + ["select postgis_full_version()"])
    state["sfcgal_extension"] = sh(psql + ["select coalesce((select extversion from pg_extension where extname='postgis_sfcgal'),'')"])

    sh(["docker", "run", "-d", "--name", n["worker"], "--network", nets["internal"]] + app_args(state, "2")
       + [IMAGE] + WORKER_COMMAND)
    check_labels(state, n["worker"])
    save_state(state)
    for _ in range(180):
        logs = subprocess.run(["docker", "logs", n["worker"]], capture_output=True, text=True)
        if " ready." in logs.stdout + logs.stderr:
            break
        if sh(["docker", "inspect", "-f", "{{.State.Running}}", n["worker"]]) != "true":
            raise RuntimeError("処理担当が起動中に止まりました: " + (logs.stdout + logs.stderr)[-2000:])
        time.sleep(1)
    else:
        raise RuntimeError("処理担当が時間内に ready になりませんでした")
    ping = sh(["docker", "exec", n["api"], "celery", "-A", "src.celery_app:celery_app", "inspect", "ping", "--json"],
              timeout=120)
    state["worker_ping"] = json.loads(ping.splitlines()[-1])
    state["worker_command"] = json.loads(sh(["docker", "inspect", "-f", "{{json .Config.Cmd}}", n["worker"]]))

    # 合成アカウント（空の DB であることを確かめてから入れる）
    password = secrets.token_urlsafe(18)
    payload = {"db": DB_NAME, "slug": ORG_SLUG, "org_name": "数量の選択肢の照合（合成）", "email": ACCOUNT,
               "password": password, "full_name": "照合 所有者"}
    code = f"PAYLOAD = {json.dumps(json.dumps(payload, ensure_ascii=False))}\n" + SEED_CODE
    state["seed"] = json.loads(sh(["docker", "exec", "-i", n["api"], "python", "-B", "-"], stdin=code).splitlines()[-1])
    write_private(credentials_path(), {"base": state["base"], "email": ACCOUNT, "password": password,
                                       "stack_id": stack_id, "commit": full})
    state["login_check"] = login_check(state["base"], ACCOUNT, password)
    if not all(r["status"] == 200 and r["ok"] for r in state["login_check"].values()):
        raise RuntimeError(f"合成アカウントでログイン・一覧の読み取りができませんでした: {state['login_check']}")

    state["published"] = {name: published_ports(name) for name in n.values()}
    exposed = {name: ports for name, ports in state["published"].items() if any(ports.values())}
    state["only_api_published_on_loopback"] = (list(exposed) == [n["api"]]
                                               and exposed[n["api"]] == {"8000/tcp": [f"127.0.0.1:{port}"]})
    if not state["only_api_published_on_loopback"]:
        raise RuntimeError(f"公開ポートが想定と違います: {exposed}")
    state["up_finished_at_utc"] = now()
    save_state(state)
    summary = public_summary(state)
    if record:
        merge_record(record, {"up": summary})
    print(json.dumps(summary, ensure_ascii=False, indent=1))


def public_summary(state):
    """記録に残す要約（秘密と、他のコンテナの細目は除く）"""
    hidden = {"_secrets", "others_before", "compose_members_before", "label_checks"}
    summary = {k: v for k, v in state.items() if k not in hidden}
    summary["label_checks_all_ok"] = all(c["ok"] for c in state.get("label_checks", []))
    summary["label_checks"] = len(state.get("label_checks", []))
    return summary


def merge_record(path, data):
    path = Path(path)
    current = json.loads(path.read_text()) if path.exists() else {}
    current.update(data)
    path.write_text(json.dumps(current, ensure_ascii=False, indent=1) + "\n")


# ---------------------------------------------------------------- status / down
def status():
    state = load_state()
    if not state:
        print(json.dumps({"state": None, "leftovers": own_resources()}, ensure_ascii=False, indent=1))
        return
    rows = {name: subprocess.run(["docker", "inspect", "-f", "{{.State.Status}} {{.Image}}", name],
                                 capture_output=True, text=True).stdout.strip() or "missing"
            for name in state["names"].values()}
    print(json.dumps({"stack_id": state["stack_id"], "commit": state["commit"], "base": state["base"],
                      "containers": rows}, ensure_ascii=False, indent=1))


def down(record):
    state = load_state() or {}
    stack_id = state.get("stack_id")
    names, nets = own_resources(stack_id)
    volumes = []
    for name in names:
        assert name.startswith(NAME_PREFIX), name
        mounts = subprocess.run(["docker", "inspect", "-f", "{{json .Mounts}}", name], capture_output=True, text=True)
        if mounts.returncode == 0:
            volumes += [m["Name"] for m in json.loads(mounts.stdout or "[]") if m.get("Type") == "volume"]
        subprocess.run(["docker", "rm", "-f", "-v", name], capture_output=True, timeout=120)
    for net in nets:
        assert net.startswith(NAME_PREFIX), net
        subprocess.run(["docker", "network", "rm", net], capture_output=True, timeout=60)
    work = state.get("work")
    if work:
        work_path = Path(work)
        assert work_path.name.startswith("work-") and work_path.parent == state_dir(), work
        shutil.rmtree(work_path, ignore_errors=True)
    credentials_path().unlink(missing_ok=True)

    names_left, nets_left = own_resources(stack_id)
    volumes_left = [v for v in volumes
                    if subprocess.run(["docker", "volume", "inspect", v], capture_output=True).returncode == 0]
    others_after = container_rows()
    before = state.get("others_before", {})
    changed = sorted(name for name in set(before) | set(others_after) if before.get(name) != others_after.get(name))
    cleanup = {
        "stack_id": stack_id, "finished_at_utc": now(),
        "containers_removed": names, "networks_removed": nets, "anonymous_volumes_removed": len(volumes),
        "containers_left": names_left, "networks_left": nets_left, "volumes_left": volumes_left,
        "workspace_removed": not (work and Path(work).exists()),
        "credentials_removed": not credentials_path().exists(),
        "port_free_after": port_is_free(state.get("port", 8831)),
        "compose_members_unchanged": (compose_members() == state.get("compose_members_before")) if state else None,
        "public_containers_unchanged": all(before.get(p) == others_after.get(p) for p in PUBLIC) if state else None,
        "fwfix_containers_unchanged": all(before.get(p) == others_after.get(p)
                                          for p in set(before) | set(others_after) if p.startswith("fwfix-"))
        if state else None,
        # 他の担当者のコンテナが同じ時間に増減することはある。名前だけ残し、ここでは失敗にしない
        "other_containers_changed": changed,
        "image_tag_unchanged": (sh(["docker", "image", "inspect", IMAGE, "--format", "{{.Id}}"])
                                == state.get("image_ids", {}).get("backend")) if state else None,
    }
    cleanup["clean"] = bool(not names_left and not nets_left and not volumes_left and cleanup["workspace_removed"]
                            and cleanup["credentials_removed"] and cleanup["port_free_after"]
                            and cleanup["public_containers_unchanged"] is not False
                            and cleanup["fwfix_containers_unchanged"] is not False)
    state_path().unlink(missing_ok=True)
    if record:
        merge_record(record, {"down": cleanup})
    print(json.dumps(cleanup, ensure_ascii=False, indent=1))
    return 0 if cleanup["clean"] else 1


def main():
    parser = argparse.ArgumentParser(description="数量の選択肢の照合に使う使い捨て環境")
    sub = parser.add_subparsers(dest="action", required=True)
    p_up = sub.add_parser("up")
    p_up.add_argument("commit", help="凍結する commit（worktree の git で解決する）")
    p_up.add_argument("--port", type=int, default=8831)
    p_up.add_argument("--worktree", default=str(DEFAULT_WORKTREE))
    p_up.add_argument("--record", help="要約を追記する JSON（秘密は書かない）")
    p_up.add_argument("--working-copy", action="store_true", help="未コミットの backend を起動前に複製し、指紋で固定する")
    sub.add_parser("status")
    p_down = sub.add_parser("down")
    p_down.add_argument("--record", help="片付けの確認結果を追記する JSON")
    args = parser.parse_args()
    if args.action == "up":
        try:
            up(args.commit, args.port, Path(args.worktree).resolve(), args.record, args.working_copy)
        except BaseException:
            print("up が失敗しました。down で片付けてください（状態ファイルは残しています）", file=sys.stderr)
            raise
        return 0
    if args.action == "status":
        status()
        return 0
    return down(args.record)


if __name__ == "__main__":
    sys.exit(main())
