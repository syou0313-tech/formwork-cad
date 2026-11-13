"""見張り（計画の追記 9: 見落としの疑い・床の網羅・黙って捨てない・帳票の未確定の文・画面）を、公開中の dev スタックへ
反映する。段 1 で作り（旧名 deploy_watch_stage1.py）、段 1 の直しから起点・枝・戻し先の画面を引数にした。

底盤の反映の道具 ../completion-condition-1/deploy_base_slab_order.py を写したもの。違いは次のとおり。
- 起点は公開中の版（--base）。作業の枝（--branch）へ main を早送りする
- 画面を入れ替える（見落としの疑いの画面・積算準備の項目）。実画面で確かめたイメージ ID を --frontend-image で渡す。
  公開中の画面と同じイメージなら入れ替えない。戻し先は --old-frontend-tag（公開中の画面のイメージを指すタグ）
- 前提の確認: 計算のコード（積算式・空間の計算・計算の定数・形の指紋・DB の移行）が起点から変わっていないこと（数量は
  変わらない）。答えの棚（反映する backend と同じ版）で、4 案件の部材が手計算と全件一致すること。全部の再計算なら、
  全部の再計算を確かめたこと。速い流し方なら、全部の再計算を確かめた最後の版からの変更が、棚の速い流し方の対象
  （数量を書き換えない所・shelf.FAST_SAFE）だけであること
- 事後の確認: 動いている API と処理担当が見張りの部品を読み込み、公開中の全部の案件で見張りが失敗なく流れること（読むだけ）

承認: 計画の追記 9（2026-11-12 17:44 JST 翔さん承認・plan mode）。--check は、公開中の処理担当へ空の依頼を 1 件往復させる。

  段 1（2026-11-12 20:17 JST に反映。引数は既定値）:
  deploy_watch.py --backup
  deploy_watch.py --check --frontend-image <実画面で確かめたイメージ ID> --frontend-commit <commit> --full-label <ラベル>
  deploy_watch.py --apply --frontend-image <実画面で確かめたイメージ ID> --frontend-commit <commit> --full-label <ラベル>
  段 1 の直し（基礎だけの案件の気づきすぎ・画面は変えない）:
  deploy_watch.py --check --base 80dc764 --branch feat/watch-stage1 --old-frontend-tag formwork-cad-frontend:watch-0c2e445 \
      --frontend-image <公開中の画面のイメージ ID> --frontend-commit 0c2e445 --full-label <ラベル> --label fix1
"""
import argparse
import datetime
import hashlib
import json
import re
import subprocess
import time
from pathlib import Path
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
ROOT = Path("/home/syou/Projects/formwork-cad")  # 公開中のコードの作業ツリー（bind mount の元）
WORKTREE = HERE.parents[2]
PRIVATE = Path("/home/syou/backups/formwork-cad/watch-stage1-deploy")
DC = ["docker", "compose", "-f", str(ROOT / "docker-compose.dev.yml")]
PROJECT_LABEL = "com.docker.compose.project=formwork-cad"
SERVICES = ("backend", "celery", "frontend", "db", "redis", "ngrok")
LIVE_BRANCH = "main"
# 起点・枝・戻し先の画面は main() で引数から決める（既定値は段 1 の反映の値）
FEATURE_BRANCH = "feat/watch-stage1"
BASE_COMMIT = "2736e82"
HEAD_SCHEMA = "20261112_reasons_member_index"
BACKEND_IMAGE = "sha256:e56384681c74acd3b384e06201471cb471d88ff547b14c3d013e01cbd015901b"
OLD_FRONTEND_TAG = "formwork-cad-frontend:base-slab-786ceea"
SHELF_DIR = HERE.parent / "answer-shelf"
OUTPUT_LIMIT = 128000
TEST_RUNS = HERE.parent / "completion-condition-1" / "test-runs"   # 全体試験の記録（run_ci_backend.py の出力先）
SHELF_HISTORY = HERE.parent / "answer-shelf" / "results" / "history.jsonl"
# 数量を決めるコード。起点から 1 つでも変わっていたら、この手順（数量は変わらない前提）では反映しない
CALCULATION_PATHS = ["backend/src/services/estimation_service.py", "backend/src/services/calculation_constants.py",
                     "backend/src/services/bottom_formwork.py", "backend/src/services/formwork_result.py",
                     "backend/src/services/spatial_calculation_service_v2.py", "backend/src/services/calculation_service.py",
                     "backend/src/services/geometry_quantity_bridge.py", "backend/src/db/queries/spatial_queries.py",
                     "backend/src/db/geometry_hash.py", "backend/src/utils/jis_round.py",
                     "backend/src/tasks/calculation_tasks.py", "backend/alembic/"]
DB_CONTAINER, DB_NAME = "formwork-db-dev", "formwork_dev"   # 退避を取る相手（公開中の DB。読むだけ）
# 配り直しまでの時間は、取込と積算の時間の上限（どちらも 24 時間）より 1 時間長い
CALCULATION_LIMIT_SECONDS = 86400
VISIBILITY_TIMEOUT_SECONDS = 86400 + 3600
TASKS = ["calculate_project_geometries", "classify_drawing_pages", "export_project_excel",
         "import_ai_batch", "import_ai_layout", "local_trial.execute"]
LOCAL_API = "http://127.0.0.1:8800/api/health"
LOCAL_PROXY = "http://127.0.0.1:3800/api/health"
LOCAL_LOGIN = "http://127.0.0.1:3800/login"
PUBLIC_HEALTH = "https://regular-varsity-reverend.ngrok-free.dev/api/health"
PING = ["docker", "exec", "formwork-celery-dev", "celery", "-A", "src.celery_app:celery_app",
        "inspect", "ping", "--timeout", "3"]


def expected_watch_version():
    """反映する枝の見張りの版（core.py の WATCH_VERSION）。動いている版が読み込んだ値と比べる"""
    text = command(["git", "-C", str(WORKTREE), "show", f"{FEATURE_BRANCH}:backend/src/services/watches/core.py"])
    return re.search(r'^WATCH_VERSION = "([^"]+)"', text, re.MULTILINE).group(1)


def expected_routes():
    """反映する枝の見張りの API の入口（括弧つきの梁の段から「直す」「取り消す」が加わる）"""
    routes = {"/projects/{project_id}/watch", "/projects/{project_id}/watch/answers"}
    text = command(["git", "-C", str(WORKTREE), "show", f"{FEATURE_BRANCH}:backend/src/api/watch.py"])
    if '"/projects/{project_id}/watch/fixes"' in text:
        routes |= {"/projects/{project_id}/watch/fixes", "/projects/{project_id}/watch/fixes/{fix_id}/undo"}
    return routes


def expected_tasks():
    """反映する枝の処理担当が持つ仕事の名前（段 2 から、図面の文字を読む read_drawing_words が加わる）"""
    names = list(TASKS)
    listed = command(["git", "-C", str(WORKTREE), "ls-tree", "--name-only", FEATURE_BRANCH, "backend/src/tasks/"])
    if "backend/src/tasks/watch_tasks.py" in listed.splitlines():
        names.append("read_drawing_words")
    return sorted(names)


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def say(**event):
    print(json.dumps({"at_utc": now(), **event}, ensure_ascii=False), flush=True)


def command(args, **kwargs):
    return subprocess.run(args, check=True, capture_output=True, text=True, **kwargs).stdout.strip()


def git(*args):
    return command(["git", "-C", str(ROOT), *args])


def query(sql):
    return command(["docker", "exec", "formwork-db-dev", "psql", "-X", "-q", "-U", "postgres",
                    "-d", "formwork_dev", "-At", "-v", "ON_ERROR_STOP=1", "-c", sql])


def redis(*args):
    return command(["docker", "exec", "formwork-redis-dev", "redis-cli", *args])


def image_id(reference):
    return command(["docker", "image", "inspect", reference, "--format", "{{.Id}}"])


def service(name):
    raw = json.loads(command(["docker", "inspect", "--format", "{{json .}}", "formwork-" + name + "-dev"]))
    state = raw["State"]
    return {"id": raw["Id"], "image": raw["Image"], "started_at": state["StartedAt"],
            "running": state["Running"], "restarting": state["Restarting"],
            "restart_count": raw["RestartCount"], "health": state.get("Health", {}).get("Status")}


def identity(names):
    return {name: {k: service(name)[k] for k in ("id", "image", "started_at")} for name in names}


def project_containers():
    rows = command(["docker", "ps", "-a", "--no-trunc", "--filter", "label=" + PROJECT_LABEL,
                    "--format", "{{.ID}} {{.Names}}"]).splitlines()
    return dict(row.split(" ", 1) for row in rows if row)


def only_live_containers():
    expected = {service(name)["id"]: "formwork-" + name + "-dev" for name in SERVICES}
    return project_containers() == expected


def fingerprints(container):
    """指紋だけ。プロセスが見る資格情報と接続先が変わっていないことを確かめる（値は書かない）"""
    code = '''import hashlib,json
from src.config import settings
print(json.dumps({name:hashlib.sha256(str(getattr(settings,name)).encode()).hexdigest()
 for name in ['JWT_SECRET_KEY','ANTHROPIC_API_KEY','ANTHROPIC_API_KEY_EXPIRES_AT','GEMINI_API_KEY',
              'AI_PROVIDER','DATABASE_URL','REDIS_URL']}))
'''
    return json.loads(command(["docker", "exec", "-i", container, "python", "-"], input=code).splitlines()[-1])


def runtime_settings(container):
    code = ("import json; from src.config import settings; "
            "print(json.dumps({'enabled':settings.LOCAL_TRIAL_LIVE_ENABLED,"
            "'organization_id':settings.LOCAL_TRIAL_ENV_ORGANIZATION_ID,'ai_provider':settings.AI_PROVIDER}))")
    return json.loads(command(["docker", "exec", container, "python", "-c", code]).splitlines()[-1])


def loaded_parts(container):
    """動いている版が、この反映の部品と設定を読み込んでいること（処理の中から聞く）"""
    code = ("import json; from src.config import settings; from src.celery_app import celery_app; "
            "import src.services.watches as watches; import src.api.watch as watch_api; "
            "print(json.dumps({'calculation_limit': settings.CALCULATION_TASK_TIME_LIMIT_SECONDS, "
            "'broker_visibility': (celery_app.conf.broker_transport_options or {}).get('visibility_timeout'), "
            "'result_visibility': (celery_app.conf.result_backend_transport_options or {}).get('visibility_timeout'), "
            "'output_limit': settings.ANTHROPIC_MAX_OUTPUT_TOKENS, "
            "'watch_version': watches.WATCH_VERSION, "
            "'watch_routes': sorted(route.path for route in watch_api.router.routes)}))")
    return json.loads(command(["docker", "exec", container, "python", "-c", code]).splitlines()[-1])


def watch_all_projects():
    """公開中の全部の案件で、見張りが失敗なく流れること（読むだけ。案件の名前は書かない）"""
    code = '''import asyncio, json
from sqlalchemy import select
from src.db.session import async_session_maker
from src.db.models import Project
from src.services.watches.service import run_watches
async def main():
    out = []
    async with async_session_maker() as db:
        for project in (await db.execute(select(Project))).scalars().all():
            result = await run_watches(db, project)
            totals = result.get("totals") or {}
            out.append({"error": result.get("error"), "count": totals.get("count"), "unresolved": totals.get("unresolved")})
        await db.rollback()
    print(json.dumps(out))
asyncio.run(main())
'''
    rows = json.loads(command(["docker", "exec", "-i", "formwork-backend-dev", "python", "-"], input=code).splitlines()[-1])
    return {"projects": len(rows), "errors": sum(1 for r in rows if r["error"]),
            "with_suspicions": sum(1 for r in rows if r["count"]), "suspicions": sum(r["count"] or 0 for r in rows),
            "unresolved": sum(r["unresolved"] or 0 for r in rows)}


def backup():
    """反映の直前の DB の退避（公開中の DB を読むだけ）。終端の行と主要な表が入っていることまで確かめる"""
    PRIVATE.mkdir(mode=0o700, exist_ok=True)
    PRIVATE.chmod(0o700)
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    target = PRIVATE / f"pre-deploy-{stamp}.sql.gz"
    script = (f"set -o pipefail; umask 077; docker exec {DB_CONTAINER} pg_dump -U postgres {DB_NAME} "
              f"| gzip > '{target}'")
    process = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
    assert process.returncode == 0, "pg_dump failed: " + process.stderr[-400:]
    target.chmod(0o600)
    subprocess.run(["gzip", "-t", str(target)], check=True)
    text = subprocess.run(["gzip", "-dc", str(target)], capture_output=True, check=True).stdout.decode("utf-8", "replace")
    tables = {name: text.count(f"\nCOPY public.{name} ") for name in
              ("projects", "floors", "members", "calculation_reasons", "drawings", "member_schedules")}
    complete = "PostgreSQL database dump complete" in text[-400:]
    assert complete and all(count == 1 for count in tables.values()), (complete, tables)
    return {"file": str(target), "bytes": target.stat().st_size, "complete": complete, "tables": tables,
            "sha256": hashlib.sha256(target.read_bytes()).hexdigest()}


def http(url):
    with urlopen(Request(url, headers={"ngrok-skip-browser-warning": "true"}), timeout=10) as response:
        return {"status": response.status, "body": json.loads(response.read())}


def ok(url):
    return http(url)["status"] == 200


def login_ok():
    with urlopen(LOCAL_LOGIN, timeout=5) as response:
        return response.status == 200


def tree_hashes(root):
    """backend の追跡対象ファイルの指紋（git の管理外の生成物・__pycache__ は除く）"""
    files = command(["git", "-C", str(root), "ls-files", "backend"]).splitlines()
    return {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in files if (root / name).is_file()}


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


def wait(predicate, seconds, interval=2):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if predicate():
                return True
        except (subprocess.SubprocessError, OSError, ValueError, KeyError):
            pass
        time.sleep(interval)
    return False


def celery_state():
    """API のコンテナの中から: 処理担当へ届き、組み込みの空の依頼が往復すること"""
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
# 仕事の数は、確認の空の依頼を送る前に数える（送った後だと、その依頼が終わりの反映前に「実行中」と数えられる）
for method in ("active", "reserved", "scheduled"):
    rows = getattr(inspect, method)() or {}
    result[method] = sum(len(v) for v in rows.values())
started = time.monotonic()
task = celery_app.send_task("celery.backend_cleanup")
task.get(timeout=30)
result["roundtrip_state"] = task.state
result["roundtrip_seconds"] = round(time.monotonic() - started, 2)
task.forget()
client = Redis.from_url(celery_app.conf.broker_url)
result["result_keys_left"] = int(client.exists("celery-task-meta-" + task.id))
print(json.dumps(result))
'''
    return json.loads(command(["docker", "exec", "-i", "formwork-backend-dev", "python", "-"], input=code).splitlines()[-1])


def avoid_watchdog_window():
    """scripts/ngrok_url_check.sh は 15 分ごとに公開 URL と処理担当を見る。止める時間をその前後から外す"""
    position = time.time() % 900
    if not 75 <= position <= 540:
        pause = (900 - position + 75) if position > 540 else (75 - position)
        say(waiting_seconds=round(pause), reason="15 分ごとの見張りの直前・直後を避ける")
        time.sleep(pause)


def save_private_log(container, name, since=None):
    PRIVATE.mkdir(mode=0o700, exist_ok=True)
    args = ["docker", "logs"] + (["--since", since] if since else []) + [container]
    raw = subprocess.run(args, capture_output=True, text=True)
    path = PRIVATE / name
    path.write_text(raw.stdout + raw.stderr)
    path.chmod(0o600)
    return str(path)


def preflight(arguments):
    problems, facts = [], {}

    def expect(condition, message):
        if not condition:
            problems.append(message)

    # 反映するコード: 本体の作業ツリーが BASE のままで、作業ブランチへ早送りできること
    facts["live_branch"] = git("branch", "--show-current")
    expect(facts["live_branch"] == LIVE_BRANCH, f"本体の作業ツリーの branch が {LIVE_BRANCH} ではない")
    facts["live_head"] = git("rev-parse", "HEAD")
    facts["feature_head"] = git("rev-parse", FEATURE_BRANCH)
    expect(facts["live_head"] == git("rev-parse", BASE_COMMIT), f"本体の作業ツリーの HEAD が起点 {BASE_COMMIT} ではない")
    expect(git("merge-base", "HEAD", FEATURE_BRANCH) == facts["live_head"], "早送りで統合できない")
    dirty = [line for line in git("status", "--porcelain").splitlines() if line]
    facts["live_dirty"] = dirty
    touched = set(git("diff", "--name-only", f"{BASE_COMMIT}..{FEATURE_BRANCH}").splitlines())
    expect(not [line for line in dirty if line[3:] in touched], "未コミットの変更が統合で書き換わるファイルにある")
    expect(not [line for line in dirty if line[3:].startswith("backend/")], "本体の backend に未コミットの変更がある")
    facts["changed_files"] = len(touched)
    facts["schema_files_changed"] = sorted(name for name in touched if name.startswith("backend/alembic/"))
    expect(not facts["schema_files_changed"], "DB の移行が含まれている（この手順の想定外）")
    deps = sorted(name for name in touched if name in ("backend/requirements.txt", "backend/constraints.txt",
                                                        "backend/Dockerfile", "backend/entrypoint.sh",
                                                        "frontend/package.json", "frontend/package-lock.json",
                                                        "docker-compose.dev.yml"))
    facts["dependency_files_changed"] = deps
    expect(not deps, "依存・起動の定義が変わっている（イメージの入替が要る。この手順の想定外）")

    # 検証の証跡（最終の commit の全体試験・画面の確認）
    # 全体試験は CI と同じ手順（run_ci_backend.py・空の DB への移行から pytest -x まで）の記録を読む
    full = TEST_RUNS / f"ci-{arguments.full_label}-result.json"
    if full.exists():
        result = json.loads(full.read_text())
        facts["full_tests"] = {"exit_code": result.get("exit_code"), "git_head": result.get("git_head"),
                               "summary_line": result.get("summary_line"), "test_suites": result.get("test_suites")}
        expect(result.get("exit_code") == 0 and result.get("alembic_ran") is True, "最終の全体試験が終了 0 ではない")
        # 試験した commit と反映する commit の間で backend が変わっていないこと（記録の commit は後から足せる）
        backend_changes = git("diff", "--name-only", f"{result.get('git_head')}..{facts['feature_head']}",
                              "--", "backend").splitlines() if result.get("git_head") else ["(git_head なし)"]
        facts["backend_changed_since_full_tests"] = backend_changes
        expect(not backend_changes, "全体試験の後に backend が変わっている")
        expect(result.get("cleaned") is True and not result.get("git_dirty"),
               "全体試験の整合の印がそろっていない（片付け・未コミットの backend の変更）")
    else:
        problems.append(f"最終の全体試験の記録が無い（{full.name}）")

    # 画面のイメージ: 検証済みの ID・compose のラベルなし
    if arguments.frontend_image:
        try:
            # 作り方によっては .Config に Labels の鍵そのものが無い（その時 {{json .Config.Labels}} は失敗する）
            labels = (json.loads(command(["docker", "image", "inspect", arguments.frontend_image,
                                          "--format", "{{json .Config}}"])) or {}).get("Labels") or {}
            facts["frontend_image"] = image_id(arguments.frontend_image)
            expect("com.docker.compose.project" not in labels, "画面のイメージに compose のラベルがある")
        except subprocess.SubprocessError:
            problems.append("画面のイメージが無い")
    else:
        problems.append("--frontend-image（実画面で確かめたイメージ ID）が指定されていない")
    if arguments.frontend_commit:
        frontend_changes = git("diff", "--name-only", f"{arguments.frontend_commit}..{facts['feature_head']}",
                               "--", "frontend").splitlines()
        facts["frontend_changed_since_image_build"] = frontend_changes
        # 試験のファイルはイメージに入らない（Next のビルドは *.test.ts(x) を読まない）。それ以外が変わっていたら作り直す
        shipped = [name for name in frontend_changes if not re.search(r"\.test\.tsx?$", name)]
        expect(not shipped, "画面のイメージを作った後に frontend が変わっている: " + ", ".join(shipped))
    else:
        problems.append("--frontend-commit（画面のイメージを作った commit）が指定されていない")
    try:
        facts["old_frontend"] = {"tag": OLD_FRONTEND_TAG, "id": image_id(OLD_FRONTEND_TAG)}
    except subprocess.SubprocessError:
        facts["old_frontend"] = {"tag": OLD_FRONTEND_TAG, "id": None}
        problems.append("戻し先の画面のイメージのタグが無い")

    facts["project_containers"] = project_containers()
    expect(only_live_containers(), "公開の 6 つ以外のコンテナに compose のラベルが付いている")
    facts["schema"] = query("SELECT version_num FROM alembic_version")
    expect(facts["schema"] == HEAD_SCHEMA, "DB の移行の版が想定と違う")
    facts["queue"] = queue_state()
    expect(facts["queue"]["queued"] == 0 and facts["queue"]["unacked"] == 0 and facts["queue"]["db_tasks"] == 0,
           "処理担当に待ち・実行中の依頼がある")
    facts["before"] = {name: service(name) for name in SERVICES}
    before = facts["before"]
    expect(before["backend"]["running"] and before["backend"]["health"] == "healthy", "API が健全ではない")
    expect(before["backend"]["image"] == BACKEND_IMAGE and before["celery"]["image"] == BACKEND_IMAGE,
           "API・処理担当のイメージが想定と違う")
    expect(before["frontend"]["image"] == facts["old_frontend"]["id"],
           "公開中の画面のイメージが、戻し先のタグ（--old-frontend-tag）と違う")
    expect(all(before[name]["running"] for name in SERVICES), "動いていないサービスがある")
    for name, url in (("api", LOCAL_API), ("proxy", LOCAL_PROXY), ("public", PUBLIC_HEALTH)):
        try:
            expect(ok(url), f"{name} の health が 200 ではない")
        except (OSError, ValueError):
            problems.append(f"{name} の health に届かない")
    facts["credential_hashes"] = fingerprints("formwork-backend-dev")
    facts["runtime_settings_before"] = runtime_settings("formwork-backend-dev")
    facts["celery_before"] = celery_state()
    expect(facts["celery_before"]["active"] == facts["celery_before"]["reserved"]
           == facts["celery_before"]["scheduled"] == 0, "処理担当が仕事中")

    # 直前の DB の退避（非公開・反映の 1 時間以内）
    dumps = sorted(PRIVATE.glob("pre-deploy-*.sql.gz")) if PRIVATE.exists() else []
    fresh = [p for p in dumps if time.time() - p.stat().st_mtime < 3600 and p.stat().st_size > 1024]
    facts["fresh_backup"] = fresh[-1].name if fresh else None
    expect(bool(fresh), "反映の 1 時間以内の DB の退避が無い")

    # 計算のコードが起点から変わっていないこと（この反映は数量を変えない）。段 3 のように、計算の根拠に印を足すだけで
    # 数量を変えない変更は --marks-only で通す。その時は、答えの棚の全部の再計算（反映する backend と同じ版）で、
    # 4 案件とも前回から変化 0 部材であることを前提にする（下の棚の確かめ）
    facts["calculation_code_changed"] = git("diff", "--name-only", f"{BASE_COMMIT}..{FEATURE_BRANCH}", "--",
                                            *CALCULATION_PATHS).splitlines()
    facts["schema_or_hash_changed"] = [name for name in facts["calculation_code_changed"]
                                       if name.startswith("backend/alembic/") or name.endswith("geometry_hash.py")]
    if arguments.marks_only:
        expect(not facts["schema_or_hash_changed"], "DB の移行・形の指紋が変わっている（印を足すだけの変更ではない）")
    else:
        expect(not facts["calculation_code_changed"], "計算のコードが変わっている（この手順の想定外）")
    # 答えの棚（反映する backend と同じ版・試験の変更は構わない）で、4 案件の部材が全件一致すること。
    # 全部の再計算なら、全部の再計算を確かめたこと。速い流し方なら、全部の再計算を確かめた最後の版からの backend の
    # 変更が、棚の速い流し方の対象（数量を書き換えない所）だけであること（棚自身も、そうでなければ速い流し方を断る）
    runs = [json.loads(line) for line in SHELF_HISTORY.read_text(encoding="utf-8").splitlines() if line.strip()] \
        if SHELF_HISTORY.exists() else []

    def backend_changed_since(commit):
        return git("diff", "--name-only", f"{commit}..{facts['feature_head']}", "--", "backend",
                   ":(exclude)backend/tests").splitlines()

    usable = [run for run in runs if run.get("mode") in ("full", "fast") and not backend_changed_since(run["commit"])]
    fulls = [run for run in runs if run.get("mode") == "full" and len(run["cases"]) == 4 and all(
        not case.get("error") and case["recalc"].get("full_recalc_confirmed") for case in run["cases"])]
    if usable:
        shelf = usable[-1]
        facts["shelf"] = {"stamp": shelf["stamp"], "commit": shelf["commit"], "mode": shelf["mode"], "cases": [
            {k: case.get(k) for k in ("case", "members", "recalc", "error", "self_flagged", "snapshot")}
            for case in shelf["cases"]]}
        expect(len(shelf["cases"]) == 4 and all(
            not case.get("error") and case["members"]["mismatch"] == 0 and case["members"]["no_value"] == 0
            and case["members"]["not_in_handcalc"] == 0 for case in shelf["cases"]),
            "答えの棚で、部材がそろっていない案件がある")
        if shelf["mode"] == "full":
            expect(all(case["recalc"]["full_recalc_confirmed"] for case in shelf["cases"]),
                   "答えの棚の全部の再計算を確かめていない案件がある")
        else:
            import sys
            sys.path.insert(0, str(SHELF_DIR))
            from shelf import FAST_SAFE  # noqa: E402 — 棚と同じ「速い流し方の対象」を使う
            last_full = fulls[-1] if fulls else None
            changed = git("diff", "--name-only", f"{last_full['commit']}..{facts['feature_head']}", "--",
                          "backend").splitlines() if last_full else ["(全部の再計算の記録なし)"]
            blocked = [name for name in changed if not name.startswith(FAST_SAFE)]
            facts["shelf"]["last_full"] = {"stamp": last_full["stamp"], "commit": last_full["commit"]} if last_full else None
            facts["shelf"]["changed_since_last_full"] = changed
            expect(last_full is not None and not blocked,
                   "全部の再計算の後に、速い流し方の対象の外が変わっている: " + ", ".join(blocked[:5]))
        if arguments.marks_only:
            # 計算のコードの変更は、全部の再計算で確かめる。最後の全部の再計算が、反映する版と同じ計算のコードで、
            # 4 案件とも前回から変化 0 部材であること（その後の変更は速い流し方の対象だけ・下で確かめる）
            last = fulls[-1] if fulls else None
            same_code = last is not None and not git("diff", "--name-only", f"{last['commit']}..{facts['feature_head']}",
                                                     "--", *CALCULATION_PATHS).splitlines()
            facts["shelf"]["marks_proof"] = {"stamp": last["stamp"], "commit": last["commit"], "changed_members": {
                case["case"]: (case.get("previous") or {}).get("changed_members") for case in last["cases"]}} if last else None
            expect(same_code, "最後の全部の再計算が、反映する版と同じ計算のコードで流れていない")
            expect(last is not None and all((case.get("previous") or {}).get("changed_members") == 0
                                            for case in last["cases"]),
                   "計算のコードを変えたのに、答えの棚で前回から変わった部材がある（印を足すだけの変更ではない）")
    else:
        problems.append("反映する backend と同じ版の答えの棚の記録が無い")

    facts["stale_projects_before"] = int(query(
        "SELECT count(*) FROM projects WHERE calculation_stale_at IS NOT NULL"))
    facts["api_requests_last_10_minutes"] = recent_api_requests(10)
    if not arguments.ignore_activity:
        expect(facts["api_requests_last_10_minutes"] == 0, "直近 10 分に API の利用がある")
    facts["problems"] = problems
    return facts


def dc(*args, report, step):
    process = subprocess.run(DC + list(args), capture_output=True, text=True, cwd=ROOT)
    report["steps"].append({"step": step, "command": " ".join(["docker compose"] + list(args)),
                            "exit_code": process.returncode, "at_utc": now(),
                            "output_tail": (process.stdout + process.stderr)[-400:]})
    if process.returncode != 0:
        raise RuntimeError(step + " failed")


def rollback_code(report):
    """早送りの前へ戻す（未コミットの HANDOFF.md などは --keep で残す）。処理担当 → API を起こす"""
    try:
        git("reset", "--keep", BASE_COMMIT)
        report["rollback_head"] = git("rev-parse", "HEAD")
        for name in ("celery-worker", "backend"):
            subprocess.run(DC + ["start", name], capture_output=True, text=True, cwd=ROOT)
        report["rollback_healthy"] = wait(lambda: ok(LOCAL_API) and ok(LOCAL_PROXY), 150)
    except Exception as error:  # noqa: BLE001
        report["rollback_error"] = f"{type(error).__name__}: {error}"
        report["rollback_healthy"] = False
    if not report.get("rollback_healthy"):
        report["manual_recovery"] = (f"git -C {ROOT} reset --keep {BASE_COMMIT} && "
                                     f"docker compose -f {ROOT}/docker-compose.dev.yml start celery-worker backend")


def apply(report, arguments):
    avoid_watchdog_window()
    assert only_live_containers(), "compose のラベルが付いた余分なコンテナがある"
    report["saved_logs"] = [save_private_log("formwork-backend-dev", "backend-before-deploy.log"),
                            save_private_log("formwork-celery-dev", "worker-before-deploy.log")]
    keep = identity(("db", "redis", "ngrok", "frontend"))
    started = time.monotonic()
    # 1. API → 処理担当の順に止める（API が止まれば新しい依頼は来ない）
    dc("stop", "backend", report=report, step="stop-backend")
    queue = queue_state()
    report["queue_after_api_stop"] = queue
    if queue["queued"] or queue["unacked"] or queue["db_tasks"]:
        dc("start", "backend", report=report, step="restart-backend-abort")
        raise RuntimeError("API を止めた時点で依頼が残っていた（処理担当は止めずに中止）")
    dc("stop", "celery-worker", report=report, step="stop-worker")
    # 2. 早送りで統合（ここで bind mount の中身が新しいコードになる）
    try:
        git("merge", "--ff-only", FEATURE_BRANCH)
        report["live_head_after"] = git("rev-parse", "HEAD")
        assert report["live_head_after"] == report["preflight"]["feature_head"], "統合後の HEAD が想定と違う"
        assert tree_hashes(ROOT) == tree_hashes(WORKTREE), "本体の backend が作業ブランチと一致しない"
        # 3. 処理担当 → API の順に起こす
        dc("start", "celery-worker", report=report, step="start-worker")
        if not wait(lambda: "pong" in command(PING, timeout=15), 120):
            raise RuntimeError("処理担当が応答しない")
        dc("start", "backend", report=report, step="start-backend")
        ready = lambda: (service("backend")["health"] == "healthy" and ok(LOCAL_API) and ok(LOCAL_PROXY)
                         and ok(PUBLIC_HEALTH))
        if not wait(ready, 180):
            raise RuntimeError("API が健全にならない")
        if query("SELECT version_num FROM alembic_version") != HEAD_SCHEMA:
            raise RuntimeError("DB の移行の版が変わった")
    except Exception:
        report["backend_failure_log"] = save_private_log("formwork-backend-dev", "backend-failure.log", since="10m")
        report["worker_failure_log"] = save_private_log("formwork-celery-dev", "worker-failure.log", since="10m")
        rollback_code(report)
        raise
    report["api_down_seconds"] = round(time.monotonic() - started, 1)
    actual = identity(("db", "redis", "ngrok", "frontend"))
    assert actual == keep, "触らないサービスが変わった"
    say(step="backend-and-worker", ready=True, api_down_seconds=report["api_down_seconds"])

    # 4. 画面: この変更は裏側だけ。今の画面のイメージと同じなら入れ替えない
    if service("frontend")["image"] == report["preflight"]["frontend_image"]:
        report["frontend_unchanged"] = True
        say(step="frontend", ready=True, unchanged=True)
        return
    keep = identity(("backend", "celery", "db", "redis", "ngrok"))
    command(["docker", "tag", arguments.frontend_image, "formwork-cad-frontend:latest"])
    assert image_id("formwork-cad-frontend:latest") == report["preflight"]["frontend_image"]
    try:
        dc("up", "-d", "--no-deps", "--no-build", "frontend", report=report, step="replace-frontend")
        ready = lambda: (service("frontend")["image"] == report["preflight"]["frontend_image"] and login_ok()
                         and ok(LOCAL_PROXY) and ok(PUBLIC_HEALTH))
        if not wait(ready, 150):
            raise RuntimeError("新しい画面がログイン画面と API の中継を返さない")
    except Exception:
        report["frontend_failure_log"] = save_private_log("formwork-frontend-dev", "frontend-failure.log", since="10m")
        command(["docker", "tag", OLD_FRONTEND_TAG, "formwork-cad-frontend:latest"])
        subprocess.run(DC + ["up", "-d", "--no-deps", "--no-build", "frontend"], capture_output=True, text=True, cwd=ROOT)
        report["frontend_rollback_ok"] = wait(lambda: login_ok() and ok(LOCAL_PROXY), 150)
        raise
    assert identity(("backend", "celery", "db", "redis", "ngrok")) == keep, "画面の入替で他のサービスが変わった"
    say(step="frontend", ready=True)

    # 数量は変わらないので、要再計算の印は付けない（付いている件数が前後で同じことを事後確認で見る）


def postcheck(report):
    before = report["preflight"]["before"]
    after = {name: service(name) for name in SERVICES}
    report["after"] = after
    checks = {}
    checks["schema_unchanged"] = query("SELECT version_num FROM alembic_version") == HEAD_SCHEMA
    keep = lambda item: {k: item[k] for k in ("id", "image", "started_at")}
    checks["db_redis_ngrok_unchanged"] = all(keep(before[n]) == keep(after[n]) for n in ("db", "redis", "ngrok"))
    checks["api_and_worker_same_container_and_image"] = all(
        after[n]["id"] == before[n]["id"] and after[n]["image"] == BACKEND_IMAGE for n in ("backend", "celery"))
    checks["frontend_on_verified_image"] = after["frontend"]["image"] == report["preflight"]["frontend_image"]
    checks["no_restart_loops"] = all(after[n]["running"] and not after[n]["restarting"]
                                     for n in ("backend", "celery", "frontend"))
    checks["only_live_containers"] = only_live_containers()
    hashes_after = {n: fingerprints("formwork-" + n + "-dev") for n in ("backend", "celery")}
    checks["credentials_and_endpoints_unchanged"] = all(h == report["preflight"]["credential_hashes"]
                                                        for h in hashes_after.values())
    settings_after = {n: runtime_settings("formwork-" + n + "-dev") for n in ("backend", "celery")}
    report["runtime_settings"] = settings_after
    checks["runtime_settings_unchanged"] = all(s == report["preflight"]["runtime_settings_before"]
                                               for s in settings_after.values())
    checks["running_source_is_feature_branch"] = (git("rev-parse", "HEAD") == report["preflight"]["feature_head"]
                                                  and tree_hashes(ROOT) == tree_hashes(WORKTREE))
    report["health"] = {"backend": http(LOCAL_API), "frontend_proxy": http(LOCAL_PROXY), "public": http(PUBLIC_HEALTH)}
    checks["health_all_200"] = all(item["status"] == 200 for item in report["health"].values())
    report["celery"] = state = celery_state()
    checks["api_reaches_worker"] = state["nodes"] == 1 and state["pong"]
    checks["worker_queue_and_tasks"] = state["queues"] == ["celery"] and state["registered"] == expected_tasks()
    checks["task_roundtrip"] = state["roundtrip_state"] == "SUCCESS" and state["result_keys_left"] == 0
    report["queue_after"] = queue_state()
    checks["idle_after"] = (state["active"] == state["reserved"] == state["scheduled"] == 0
                            and report["queue_after"]["queued"] == 0 and report["queue_after"]["db_tasks"] == 0)
    # docker の StartedAt は UTC。末尾の Z を付けないと手元の時刻（JST）として読まれ、9 時間前からになる
    since = {n: after[n]["started_at"][:19] + "Z" for n in ("backend", "celery")}
    logs = {n: subprocess.run(["docker", "logs", "--since", since[n], "formwork-" + n + "-dev"],
                              capture_output=True, text=True) for n in ("backend", "celery")}
    text = {n: item.stdout + item.stderr for n, item in logs.items()}
    report["log_scan_since_start"] = {n: {"tracebacks": body.count("Traceback (most recent call last)"),
                                          "errors": len(re.findall(r"\bERROR\b", body))} for n, body in text.items()}
    report["log_scan_since_start"]["celery"]["ready"] = " ready." in text["celery"]
    checks["logs_clean_since_start"] = (report["log_scan_since_start"]["celery"]["ready"]
                                        and all(v["tracebacks"] == 0 for v in report["log_scan_since_start"].values()))
    parts = {n: loaded_parts("formwork-" + n + "-dev") for n in ("backend", "celery")}
    report["loaded_parts"] = parts
    checks["new_parts_loaded"] = all(
        item["calculation_limit"] == CALCULATION_LIMIT_SECONDS
        and item["broker_visibility"] == item["result_visibility"] == VISIBILITY_TIMEOUT_SECONDS
        and item["output_limit"] == OUTPUT_LIMIT and item["watch_version"] == expected_watch_version()
        and expected_routes() <= set(item["watch_routes"])
        for item in parts.values())
    report["watch_all_projects"] = watch_all = watch_all_projects()
    checks["watch_runs_on_every_project"] = watch_all["projects"] > 0 and watch_all["errors"] == 0
    checks["stale_marks_unchanged"] = int(query(
        "SELECT count(*) FROM projects WHERE calculation_stale_at IS NOT NULL")) == report["preflight"]["stale_projects_before"]
    report["checks"] = checks
    assert all(checks.values()), "反映後の確認に失敗: " + ", ".join(n for n, p in checks.items() if not p)


def without_hashes(report):
    note = "メモリの中で比べた（値は書かない）"
    safe = json.loads(json.dumps(report))
    pre = safe.get("preflight", {})
    if isinstance(pre.get("credential_hashes"), dict):
        pre["credential_hashes"] = {"compared_settings": sorted(pre["credential_hashes"]), "values": note}
    return safe


def main():
    global BASE_COMMIT, FEATURE_BRANCH, OLD_FRONTEND_TAG
    parser = argparse.ArgumentParser()
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--backup", action="store_true")
    action.add_argument("--check", action="store_true")
    action.add_argument("--apply", action="store_true")
    parser.add_argument("--frontend-image", help="実画面で確かめた画面のイメージ ID（sha256:...）")
    parser.add_argument("--frontend-commit", help="その画面のイメージを作った commit")
    parser.add_argument("--full-label", default="final-full", help="最終の全体試験の記録のラベル")
    parser.add_argument("--ignore-activity", action="store_true")
    parser.add_argument("--base", default=BASE_COMMIT, help="公開中の版（本体の作業ツリーの今の commit）")
    parser.add_argument("--branch", default=FEATURE_BRANCH, help="早送りする作業の枝")
    parser.add_argument("--old-frontend-tag", default=OLD_FRONTEND_TAG, help="公開中の画面のイメージを指すタグ（戻し先）")
    parser.add_argument("--label", default="", help="記録のファイル名に付けるラベル（段 1 は空）")
    parser.add_argument("--marks-only", action="store_true",
                        help="計算のコードの変更が、根拠に印を足すだけ（数量は変えない）の時。棚の全部の再計算で変化 0 部材を求める")
    parser.add_argument("--authorization", default="計画 docs/plans/2026-11-11-real-reading-plan.md の追記 9 の段 1"
                        "（見張り: 見落としの疑い・床の網羅・黙って捨てない・帳票の未確定の文・画面。2026-11-12 17:44 JST 翔さん承認・plan mode）",
                        help="この反映の承認（計画と承認の日時）。記録に残す")
    arguments = parser.parse_args()
    BASE_COMMIT, FEATURE_BRANCH, OLD_FRONTEND_TAG = arguments.base, arguments.branch, arguments.old_frontend_tag
    assert re.fullmatch(r"[0-9a-f]{7,40}", BASE_COMMIT) and re.fullmatch(r"[A-Za-z0-9._/-]+", FEATURE_BRANCH)
    assert arguments.label == "" or re.fullmatch(r"[a-z0-9-]+", arguments.label)
    if arguments.backup:
        say(backup=backup())
        return
    report = {"started_at_utc": now(), "mode": "check" if arguments.check else "apply", "steps": [],
              "order": ["stop backend", "stop celery-worker", "merge --ff-only", "start celery-worker",
                        "start backend", "frontend image"],
              "authorization": arguments.authorization}
    suffix = f"-{arguments.label}" if arguments.label else ""
    target = HERE / (f"deploy-watch{suffix}-preflight.json" if arguments.check else f"deploy-watch{suffix}-result.json")
    report["base"], report["branch"] = BASE_COMMIT, FEATURE_BRANCH
    try:
        report["preflight"] = preflight(arguments)
        say(preflight_problems=report["preflight"]["problems"])
        if arguments.apply:
            assert not report["preflight"]["problems"], "前提がそろっていない"
            apply(report, arguments)
            postcheck(report)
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
