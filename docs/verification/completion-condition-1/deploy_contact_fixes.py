"""接続を見る押し出しと床の外形の帯の直し（計画の追記 7 の確認 H・I）を、公開中の dev スタックへ反映する。

確認 F2 の反映の道具 deploy_base_slab_order.py を写したもの。違いは次のとおり。
- 起点は公開中の版（main の 862e72b）で、作業の枝 feat/condition1-gifu へ main を早送りする。退避と記録の置き場が違う
- 画面は変わらない（--frontend-image に今の画面のイメージを渡し、入れ替えない）
- 前提の確認: 退避の複製で、直す前（公開中・0faf50b と backend が同じ）と後の版で全部の案件を再計算した値が部材ごとに同じ
  （run_condition1.py の regress の結果 condition1-result.json の regression）
- 事後の確認: 動いている API と処理担当が、押し出し 0.25mm（CONTACT_PROBE_M）と形の計算の版 v15 を読み込んでいること

承認: 計画の追記 7（2026-11-12 12:18 JST 承認・plan mode）。--check は、公開中の処理担当へ空の依頼を 1 件往復させる。

  deploy_contact_fixes.py --backup
  deploy_contact_fixes.py --check --frontend-image <今の画面のイメージ ID> --frontend-commit 786ceea --full-label <ラベル>
  deploy_contact_fixes.py --apply --frontend-image <今の画面のイメージ ID> --frontend-commit 786ceea --full-label <ラベル>

計画の追記 10（2026-11-13・読取の誤差のすき間 2mm 以下を接続として数える・形の計算の版 v16）から、起点・枝・比べの記録・
期待する版を引数で渡す（既定値は追記 7 の値）。追記 10 は数量が変わる直しなので、退避の複製の再計算で変わる部材の数を
--expect-changed で渡し、変わったのが型枠の値だけ（コンクリートの体積・固定・底面の扱いは同じ）であることを確かめる:
  deploy_contact_fixes.py --backup --private <置き場>
  deploy_contact_fixes.py --check --base 894c5b6 --branch fix/contact-gap --private <置き場> \
      --regression condition1-gap-result.json --regression-dump <比べに使った退避> --expect-changed <部材の数> \
      --expect-algorithm geometry-v16-contact-gap-2mm --expect-contact-gap 0.002 \
      --old-frontend-tag <公開中の画面のタグ> --old-frontend-id <その ID> --frontend-image <その ID> \
      --frontend-commit <その画面を作った commit> --full-label <ラベル> --label gap --plan "<承認の文>"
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
PRIVATE = Path("/home/syou/backups/formwork-cad/contact-fixes-deploy")
DC = ["docker", "compose", "-f", str(ROOT / "docker-compose.dev.yml")]
PROJECT_LABEL = "com.docker.compose.project=formwork-cad"
SERVICES = ("backend", "celery", "frontend", "db", "redis", "ngrok")
LIVE_BRANCH = "main"
FEATURE_BRANCH = "feat/condition1-gifu"
BASE_COMMIT = "862e72b"
HEAD_SCHEMA = "20261112_reasons_member_index"
BACKEND_IMAGE = "sha256:e56384681c74acd3b384e06201471cb471d88ff547b14c3d013e01cbd015901b"
OLD_FRONTEND_TAG = "formwork-cad-frontend:base-slab-786ceea"
OLD_FRONTEND_ID = "sha256:cecfdd3eca281bbcedfa6827df0fd7f3a67e84580394b84a1060a29c7890b0e3"
OUTPUT_LIMIT = 128000
REGRESSION = HERE / "condition1-result.json"
REGRESSION_DETAIL = Path("/home/syou/backups/formwork-cad/completion-condition-1/regression-detail.json")
# 全案件の再計算の比べに使った退避（run_condition1.py の DUMP・確認 E の反映の直前の退避）。この後に公開環境の利用が
# 無ければ、反映の直前の DB と同じ中身で比べたことになる（利用があれば止めて、直前の退避で比べ直す）
REGRESSION_DUMP_UTC = "2026-11-11T19:50:19Z"
REGRESSION_DUMP_SHA256 = "97380470f1e8758f7baa9a5e3b6e64338c06298db21894a39d5eeaea7f422e84"
REGRESSION_DUMP = Path("/home/syou/backups/formwork-cad/real-reading-5-outlim-deploy/pre-deploy-20261111T195019Z.sql.gz")
# 反映後に動いている版が読み込んでいるべき値（追記 7 の既定。追記 10 は main() で引数から決める）
EXPECT_ALGORITHM = "geometry-v15-contact-probe-quarter-mm-slab-band"
EXPECT_CONTACT_GAP = None
# 退避の複製の再計算で、直す前と後で値が変わってよい部材の数（None は 0 でなければ止める＝数量が変わらない直し）
EXPECT_CHANGED = None
LABEL = "contact"
AUTHORIZATION = ("計画 docs/plans/2026-11-11-real-reading-plan.md の追記 7 の確認 H・I"
                 "（接続を見る押し出しを 0.25mm に・床の外形の帯を床板が届いている所に限る。"
                 "2026-11-12 12:18 JST 翔さん承認・plan mode）")
# 再計算で変わってよい列（型枠の値だけ。形・体積・人の指定は変わらない）
FORMWORK_FIELDS = {"adopted", "formwork_area", "formwork_area_sfcgal"}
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


def expected_tasks():
    """反映する枝の処理担当が持つ仕事の名前（見張りの段 2 から、図面の文字を読む read_drawing_words が加わる。
    ../2026-11-12-watch/deploy_watch.py と同じ見方・2026-11-13 に足した）"""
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
            "import src.services.plan_vertical_members as plan; "
            "from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2; "
            "print(json.dumps({'calculation_limit': settings.CALCULATION_TASK_TIME_LIMIT_SECONDS, "
            "'progress_note': settings.CALCULATION_PROGRESS_NOTE_INTERVAL_SECONDS, "
            "'broker_visibility': (celery_app.conf.broker_transport_options or {}).get('visibility_timeout'), "
            "'result_visibility': (celery_app.conf.result_backend_transport_options or {}).get('visibility_timeout'), "
            "'plan_vertical_choices': sorted(plan.CHOICES), "
            "'keeps_going_after_one_failed_member': hasattr(SpatialCalculationServiceV2, '_mark_member_uncalculated'), "
            "'record_problems_listed': all(hasattr(__import__('src.services.member_evidence_review', fromlist=['x']), name) "
            "for name in ('_RECORD_PROBLEMS', 'is_record_problem', 'clear_reviewer_checks')), "
            "'output_limit': settings.ANTHROPIC_MAX_OUTPUT_TOKENS, "
            "'base_slab_order': __import__('src.services.calculation_constants', fromlist=['x']).member_order_kind('SLB', 'base'), "
            "'ground_slab_order': __import__('src.services.calculation_constants', fromlist=['x']).member_order_kind('SLB', 'exclude'), "
            "'base_slab_rank': __import__('src.services.calculation_constants', fromlist=['x']).ORDER_KIND_PRIORITY_MAP.get('BSE'), "
            "'contact_probe': __import__('src.services.calculation_constants', fromlist=['x']).CONTACT_PROBE_M, "
            "'contact_gap': getattr(__import__('src.services.calculation_constants', fromlist=['x']), 'CONTACT_GAP_M', None), "
            "'algorithm': __import__('src.db.geometry_hash', fromlist=['x']).GEOMETRY_ALGORITHM_VERSION}))")
    return json.loads(command(["docker", "exec", container, "python", "-c", code]).splitlines()[-1])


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


def dump_tables_changed(old_path, new_path):
    """2 つの退避（pg_dump の平文を gzip したもの）で、COPY の中身が違う表の名前（中身は出さない）"""
    import gzip

    def sections(path):
        out, current = {}, None
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("COPY public."):
                    current = line.split()[1]
                    out[current] = []
                elif line.startswith("\\."):
                    current = None
                elif current:
                    out[current].append(line)
        return {name: hashlib.sha256("".join(sorted(rows)).encode()).hexdigest() for name, rows in out.items()}

    old, new = sections(old_path), sections(new_path)
    return sorted(name for name in set(old) | set(new) if old.get(name) != new.get(name))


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
    full = HERE / "test-runs" / f"ci-{arguments.full_label}-result.json"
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
            labels = json.loads(command(["docker", "image", "inspect", arguments.frontend_image,
                                         "--format", "{{json .Config.Labels}}"])) or {}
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
    expect(image_id(OLD_FRONTEND_TAG) == OLD_FRONTEND_ID, "戻し先の画面のイメージのタグが想定と違う")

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
    expect(before["frontend"]["image"] == OLD_FRONTEND_ID, "画面のイメージが想定と違う")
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

    # 退避の複製で、直す前（公開中の版）と後（反映する版）で全部の案件を再計算し、部材ごとに同じこと
    if REGRESSION.exists():
        recorded = json.loads(REGRESSION.read_text())
        regression = recorded.get("regression") or {}
        facts["regression"] = {key: regression.get(key) for key in (
            "old_commit", "new_commit", "projects", "members", "changed_members", "all_completed",
            "base_slab_marked_members", "ground_slab_marked_members")}
        # 直す前の版は、今の公開の版と backend が同じこと（記録だけの commit は後から足せる）
        old = regression.get("old_commit")
        expect(bool(old) and not git("diff", "--name-only", f"{old}..{facts['live_head']}", "--", "backend",
                                     ":(exclude)backend/tests").splitlines(),
               "比べた直す前の版と、今の公開の版の backend（試験を除く）が違う")
        expect(recorded.get("dump_sha256") == REGRESSION_DUMP_SHA256, "比べに使った退避が想定と違う")
        compared = regression.get("new_commit")
        # 比べた後の変更は試験だけなら構わない（数量を出すコードは同じ）
        expect(bool(compared) and not git("diff", "--name-only", f"{compared}..{facts['feature_head']}",
                                          "--", "backend", ":(exclude)backend/tests").splitlines(),
               "比べた後に backend（試験を除く）が変わっている")
        if EXPECT_CHANGED is None:
            expect(regression.get("changed_members") == 0 and regression.get("all_completed") is True,
                   "直す前と後で再計算の値が変わる部材がある（または計算が終わらない案件がある）")
        else:
            # 数量が変わる直し（追記 10）: 変わる部材の数が確かめた数と同じで、変わったのが型枠の値だけ
            expect(regression.get("changed_members") == EXPECT_CHANGED and regression.get("all_completed") is True,
                   f"再計算で値が変わる部材が {regression.get('changed_members')} 個（確かめた数 {EXPECT_CHANGED}）"
                   "か、計算が終わらない案件がある")
            detail_path = REGRESSION_DETAIL
            detail = json.loads(detail_path.read_text()) if detail_path.exists() else {}
            changed_rows = detail.get("changed") or []
            # 詳細は regress のたびに書き直されるので、比べの記録と同じ 2 つの版の比べであることを確かめる
            same_run = all((detail.get("summary") or {}).get(key) == regression.get(key) for key in (
                "old_commit", "new_commit", "changed_members", "members"))
            expect(same_run, "変わった部材の詳細が、比べの記録と別の比べのもの（regress をやり直す）")
            other_fields = sorted({field for row in changed_rows for field in (row.get("diff") or {})} - FORMWORK_FIELDS)
            missing = [row["id"] for row in changed_rows if row.get("missing_in")]
            facts["regression_changed_fields"] = sorted({field for row in changed_rows for field in (row.get("diff") or {})})
            expect(len(changed_rows) == EXPECT_CHANGED and not other_fields and not missing,
                   f"再計算で型枠の値でない列が変わった・部材が欠けた（{other_fields}・{len(missing)} 個）")
    else:
        problems.append("直す前と後の版で全部の案件を再計算した比べの記録が無い（run_condition1.py regress）")
    # 比べに使った退避と、反映の直前の退避（--backup）を表ごとに比べる（2026-11-12）。ログインの跡（users・refresh_tokens）
    # だけ変わってよく、ほかの表（案件・階・部材・計算根拠・図面など）が全部同じなら、比べは今の公開 DB の中身で
    # 行ったことになる。利用（API の記録）の数も事実として残す
    regression_dump = REGRESSION_DUMP
    facts["regression_dump"] = {"file": regression_dump.name, "taken_at_utc": REGRESSION_DUMP_UTC,
                                "sha256_matches": hashlib.sha256(regression_dump.read_bytes()).hexdigest()
                                == REGRESSION_DUMP_SHA256}
    expect(facts["regression_dump"]["sha256_matches"], "比べに使った退避の指紋が想定と違う")
    if fresh:
        changed = dump_tables_changed(regression_dump, fresh[-1])
        facts["tables_changed_since_regression_dump"] = changed
        login_traces = {"public.users", "public.refresh_tokens"}
        expect(set(changed) <= login_traces,
               "比べに使った退避の後に、ログインの跡でない表が変わっている（直前の退避で比べ直す）: " + ", ".join(changed))
    since = subprocess.run(["docker", "logs", "--since", REGRESSION_DUMP_UTC, "formwork-backend-dev"],
                           capture_output=True, text=True)
    body = since.stdout + since.stderr
    facts["api_requests_since_regression_dump"] = len(re.findall(r'"(GET|POST|PUT|PATCH|DELETE) /api/(?!health)', body))
    facts["api_writes_since_regression_dump"] = len(re.findall(
        r'"(POST|PUT|PATCH|DELETE) /api/(?!health)(?!auth/(login|refresh|logout))', body))
    facts["background_tasks_since_regression_dump"] = int(query(
        f"SELECT count(*) FROM background_tasks WHERE created_at >= '{REGRESSION_DUMP_UTC}'"))
    expect(facts["api_writes_since_regression_dump"] == 0 and facts["background_tasks_since_regression_dump"] == 0,
           "比べに使った退避の後に、ログイン以外の書込か処理担当の依頼がある")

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
        and item["plan_vertical_choices"] == ["above", "auto", "below"]
        and item["keeps_going_after_one_failed_member"] and item["record_problems_listed"]
        and item["output_limit"] == OUTPUT_LIMIT
        and item["base_slab_order"] == "BSE" and item["ground_slab_order"] == "SLB"
        and item["base_slab_rank"] == 3.5
        and item["contact_probe"] == 0.00025
        and item["contact_gap"] == EXPECT_CONTACT_GAP
        and item["algorithm"] == EXPECT_ALGORITHM for item in parts.values())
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
    global BASE_COMMIT, FEATURE_BRANCH, PRIVATE, REGRESSION, REGRESSION_DUMP, REGRESSION_DUMP_UTC, REGRESSION_DUMP_SHA256
    global EXPECT_ALGORITHM, EXPECT_CONTACT_GAP, EXPECT_CHANGED, OLD_FRONTEND_TAG, OLD_FRONTEND_ID, LABEL, AUTHORIZATION
    parser = argparse.ArgumentParser()
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--backup", action="store_true")
    action.add_argument("--check", action="store_true")
    action.add_argument("--apply", action="store_true")
    parser.add_argument("--frontend-image", help="実画面で確かめた画面のイメージ ID（sha256:...）")
    parser.add_argument("--frontend-commit", help="その画面のイメージを作った commit")
    parser.add_argument("--full-label", default="final-full", help="最終の全体試験の記録のラベル")
    parser.add_argument("--ignore-activity", action="store_true")
    # 計画の追記 10 から（既定値は追記 7 の値）
    parser.add_argument("--base", default=BASE_COMMIT, help="公開中の版（本体の作業ツリーの HEAD）")
    parser.add_argument("--branch", default=FEATURE_BRANCH, help="反映する作業の枝")
    parser.add_argument("--private", default=str(PRIVATE), help="退避と記録の置き場（非公開）")
    parser.add_argument("--regression", default=REGRESSION.name, help="run_condition1.py の比べの記録（この道具と同じ場所）")
    parser.add_argument("--regression-dump", default=str(REGRESSION_DUMP), help="比べに使った退避")
    parser.add_argument("--expect-changed", type=int, default=None, help="再計算で値が変わってよい部材の数")
    parser.add_argument("--expect-algorithm", default=EXPECT_ALGORITHM)
    parser.add_argument("--expect-contact-gap", type=float, default=None)
    parser.add_argument("--old-frontend-tag", default=OLD_FRONTEND_TAG, help="戻し先の画面（公開中の画面）のタグ")
    parser.add_argument("--old-frontend-id", default=OLD_FRONTEND_ID)
    parser.add_argument("--label", default=LABEL, help="記録のファイルの名前（deploy-<label>-result.json）")
    parser.add_argument("--plan", default=AUTHORIZATION, help="承認の文（記録に残す）")
    arguments = parser.parse_args()
    BASE_COMMIT, FEATURE_BRANCH, PRIVATE = arguments.base, arguments.branch, Path(arguments.private)
    REGRESSION = HERE / arguments.regression
    REGRESSION_DUMP = Path(arguments.regression_dump)
    stamp = re.search(r"(\d{8}T\d{6}Z)", REGRESSION_DUMP.name)
    if REGRESSION_DUMP != Path(parser.get_default("regression_dump")):
        assert stamp, "比べに使った退避の名前に時刻（YYYYMMDDTHHMMSSZ）が無い"
        REGRESSION_DUMP_UTC = datetime.datetime.strptime(stamp.group(1), "%Y%m%dT%H%M%SZ").strftime("%Y-%m-%dT%H:%M:%SZ")
        # 指紋の決め手は比べの記録（run_condition1.py が up の時に退避から取った dump_sha256）。ここでは記録の値を
        # 期待の値にし、渡した退避の指紋と照らす（自分の指紋どうしを比べて必ず通る形にしない・レビューの指摘）
        recorded = json.loads(REGRESSION.read_text()) if REGRESSION.exists() else {}
        REGRESSION_DUMP_SHA256 = recorded.get("dump_sha256") or "（比べの記録に退避の指紋が無い）"
    EXPECT_ALGORITHM, EXPECT_CONTACT_GAP, EXPECT_CHANGED = (arguments.expect_algorithm, arguments.expect_contact_gap,
                                                           arguments.expect_changed)
    OLD_FRONTEND_TAG, OLD_FRONTEND_ID = arguments.old_frontend_tag, arguments.old_frontend_id
    LABEL, AUTHORIZATION = arguments.label, arguments.plan
    if arguments.backup:
        say(backup=backup())
        return
    report = {"started_at_utc": now(), "mode": "check" if arguments.check else "apply", "steps": [],
              "order": ["stop backend", "stop celery-worker", "merge --ff-only", "start celery-worker",
                        "start backend", "frontend image"],
              "authorization": AUTHORIZATION}
    target = HERE / (f"deploy-{LABEL}-preflight.json" if arguments.check else f"deploy-{LABEL}-result.json")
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
