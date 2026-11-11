"""型枠の区分・受け皿・計算を最後まで通す変更（2026-11-11 計画の追記 2 の「確認 2・3」）を公開中の dev スタックへ反映する。

確認 2 だけの反映の道具 deploy_calc_through.py を写したもの。違いは次のとおり。
- 統合する枝は feat/real-reading-4（確認 2 の feat/real-reading-3 を含む）・退避と記録の置き場
- **DB の移行を含む**（backend/alembic/versions に足したファイルだけ。`members` の空を許す 2 列 side_class・bottom_class と、
  計算根拠の表を部材で引く索引＝計画の追記 3 の確認 B）。既にある移行のファイルが変わっていたら進めない
- 起こす順を変える: **API を先に起こす**（entrypoint の `alembic upgrade head` が DB の移行を実行する）→ 健全になり、
  DB の版と足した列を確かめてから、処理担当を起こす
- **戻し方を変える**: DB の移行が済んだ後にコードだけを前の版へ戻すと、前の版の entrypoint の `alembic upgrade head` が
  DB の版を知らずに落ち、API も処理担当も起動しない（rollback_rehearsal.py で、公開環境の控えの複製を使って確かめた）。
  戻す時は、(1) コードを戻し、移行のファイルだけを本体の作業ツリーに残して起こす → (2) 起きたら、足した列に値が
  無いことを確かめて `alembic downgrade <前の版>` → (3) 残したファイルを外す。足した列に値がある時は下げない（人が判断）
- 画面の入替に失敗した時は、画面だけでなく裏側も戻す（新しい裏側と前の画面の組み合わせを残さない）
- 前提の確認に足す: 戻し方の予行の記録（rollback-rehearsal-result.json）が、今の公開の版と、反映する移行のファイルの
  ものであること。直前の退避の複製で今の版と反映する版を比べた記録（gate-diff-deploy-result.json）
- 事後の確認に足す: DB の版が新しい版・足した列がある・足した列に値が無い・部材の数と数量の要約が反映の前後で同じ・
  動いている版が区分と受け皿の部品を読み込んでいる・積算式のソースの指紋の守りが通っている

依存の変更なし・数量の式は変えていないので、要再計算の印は付けない。
翔さんの確認（計画の追記 2「確認 2・3 の公開環境への反映（DB の移行を含む）は、検証が済んだ時点で改めて確認を取る」）は、
計画の追記 3 の確認 A・B として 2026-11-12 00:42 JST に承認された。--check は、公開中の処理担当へ空の依頼を 1 件往復させる。

公開中の API（formwork-backend-dev）と処理担当（formwork-celery-dev）は、本体の作業ツリー
~/Projects/formwork-cad/backend をそのまま読む（bind mount）。依存は変えていないので、イメージは入れ替えない。
コードの反映は:

  1. API → 処理担当の順に止める（新しい依頼を受けない・旧新のコードが混ざらない）
  2. 本体の作業ツリーで codex/cad-preflight-bottom-audit を feat/real-reading-4 へ早送り統合
  3. API を起こす（`start`。コンテナは作り直さない。起動時の alembic upgrade head で DB の移行が走る）→ 健全・DB の版・
     足した列を確かめる → 処理担当を起こす
  4. 画面は検証済みのイメージ ID を formwork-cad-frontend:latest に付け、`up -d --no-deps --no-build frontend`

守ること（AGENTS.md「反映の注意」）: サービス名なしの `up -d`・`--build`・`--remove-orphans`・`down` は使わない。
DB・Redis・ngrok のコンテナは触らない。AI へは送らない。資格情報の値は出力しない（指紋をメモリで比べるだけ）。

  deploy_face_classes.py --backup                                                                          # 直前の DB の退避
  export FWRR_GATE_DIR=<非公開の置き場> FWRR_GATE_RESULT=$PWD/gate-diff-deploy-result.json
  python3 gate_diff.py up <その退避> && python3 gate_diff.py snap old 9f55353 \
      && python3 gate_diff.py snap new feat/real-reading-4 && python3 gate_diff.py compare old new && python3 gate_diff.py down
  deploy_face_classes.py --check --frontend-image <id> --frontend-commit <commit> --full-label c3final     # 前提の確認（処理担当へ空の依頼を 1 件）
  deploy_face_classes.py --apply --frontend-image <id> --frontend-commit <commit> --full-label c3final     # 反映（確認の後）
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
PRIVATE = Path("/home/syou/backups/formwork-cad/real-reading-4-deploy")
DC = ["docker", "compose", "-f", str(ROOT / "docker-compose.dev.yml")]
PROJECT_LABEL = "com.docker.compose.project=formwork-cad"
SERVICES = ("backend", "celery", "frontend", "db", "redis", "ngrok")
LIVE_BRANCH = "codex/cad-preflight-bottom-audit"
FEATURE_BRANCH = "feat/real-reading-4"
BASE_COMMIT = "9f55353"
OLD_SCHEMA = "20261110_local_trial_workflow"   # 反映の前の DB の版（今の公開の版）
VERSIONS = "backend/alembic/versions"
# この反映の移行で足す列（確かめる分だけ。索引などほかの移行は、DB の版が新しい版になったことで確かめる）
NEW_COLUMNS = ["bottom_class", "side_class"]
# この反映の移行で足す索引（追記 3 の確認 B。計算根拠の表を部材で引く）
NEW_INDEX = "ix_calculation_reasons_member_id"
BACKEND_IMAGE = "sha256:e56384681c74acd3b384e06201471cb471d88ff547b14c3d013e01cbd015901b"
OLD_FRONTEND_TAG = "formwork-cad-frontend:real-reading-2-d53ef53"
OLD_FRONTEND_ID = "sha256:f3057afc34f988ebbc1e3a53f1127e2ef7d32cf7ab2dbb45f50f5e7efcc7909d"
GATE_DIFF = HERE / "gate-diff-deploy-result.json"   # gate_diff.py を FWRR_GATE_RESULT でここへ出す
REHEARSAL = HERE / "rollback-rehearsal-result.json"  # rollback_rehearsal.py（戻し方の予行）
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


def schema():
    return query("SELECT version_num FROM alembic_version")


def new_columns():
    names = ", ".join(f"'{name}'" for name in NEW_COLUMNS)
    return sorted(query("SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' "
                        f"AND table_name = 'members' AND column_name IN ({names})").splitlines())


def new_index_present():
    return query("SELECT count(*) FROM pg_indexes WHERE schemaname = 'public' "
                 f"AND tablename = 'calculation_reasons' AND indexname = '{NEW_INDEX}'") == "1"


def class_values():
    """足した列に値が入っている部材の数（列が無い時は 0）"""
    if new_columns() != NEW_COLUMNS:
        return 0
    return int(query("SELECT count(*) FROM members WHERE side_class IS NOT NULL OR bottom_class IS NOT NULL"))


def quantity_summary():
    """部材の数・確認済みの数・数量の合計と、部材ごとの値の要約（反映の前後で同じことを確かめる。読むだけ）"""
    row = query(
        "SELECT count(*), count(*) FILTER (WHERE is_confirmed), "
        "round(COALESCE(sum(formwork_area_sfcgal), 0)::numeric, 2), round(COALESCE(sum(concrete_volume), 0)::numeric, 3), "
        "md5(COALESCE(string_agg(id::text || ':' || COALESCE(formwork_area_sfcgal::text, '') || ':' || "
        "COALESCE(concrete_volume::text, '') || ':' || COALESCE(is_confirmed::text, '') || ':' || "
        "COALESCE(is_deleted::text, ''), ',' ORDER BY id::text), '')), "
        "(SELECT count(*) FROM calculation_reasons), (SELECT count(*) FROM projects) FROM members").split("|")
    return dict(zip(("members", "confirmed", "formwork_area", "concrete_volume", "member_values_md5",
                     "calculation_reasons", "projects"), row))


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
            "import src.services.face_classes as face_classes; import src.services.unplaced_labels as unplaced; "
            "import src.services.floor_origin_alignment as alignment; "
            "import src.services.geometry_quantity_bridge as bridge; from src.db.models import Member; "
            "from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2; "
            "print(json.dumps({'calculation_limit': settings.CALCULATION_TASK_TIME_LIMIT_SECONDS, "
            "'progress_note': settings.CALCULATION_PROGRESS_NOTE_INTERVAL_SECONDS, "
            "'broker_visibility': (celery_app.conf.broker_transport_options or {}).get('visibility_timeout'), "
            "'result_visibility': (celery_app.conf.result_backend_transport_options or {}).get('visibility_timeout'), "
            "'plan_vertical_choices': sorted(plan.CHOICES), "
            "'keeps_going_after_one_failed_member': hasattr(SpatialCalculationServiceV2, '_mark_member_uncalculated'), "
            "'member_has_face_classes': hasattr(Member, 'side_class') and hasattr(Member, 'bottom_class'), "
            "'face_class_parts': hasattr(face_classes, 'symbol_key') and hasattr(unplaced, 'schedule_labels') "
            "and hasattr(alignment, 'agreed_lines'), "
            "'calculation_source_fingerprint_current': bridge._engine_version_current()}))")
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
    # DB の移行: versions に足したファイルだけ（既にある移行・alembic の設定が変わっていたら進めない）
    added = sorted(name for name in git("diff", "--name-only", "--diff-filter=A", f"{BASE_COMMIT}..{FEATURE_BRANCH}",
                                        "--", VERSIONS).splitlines() if name.endswith(".py"))
    facts["schema_files_added"] = added
    facts["schema_files_changed_otherwise"] = sorted(
        name for name in touched if name.startswith("backend/alembic/") and name not in added)
    expect(bool(added), "DB の移行のファイルが無い（この手順は移行を含む反映のためのもの）")
    expect(not facts["schema_files_changed_otherwise"], "既にある移行のファイル・alembic の設定が変わっている")
    # 戻し方の予行（rollback_rehearsal.py）: 今の公開の版と、反映する移行のファイルのものであること
    if REHEARSAL.exists():
        rehearsal = json.loads(REHEARSAL.read_text())
        facts["rollback_rehearsal"] = {key: rehearsal.get(key) for key in (
            "passed", "old_commit", "new_commit", "old_alembic", "migration_files_added")}
        expect(rehearsal.get("passed") is True, "戻し方の予行が合格していない")
        expect(rehearsal.get("old_commit") == facts["live_head"], "戻し方の予行の元の版が、今の公開の版ではない")
        expect(rehearsal.get("migration_files_added") == added, "戻し方の予行の移行のファイルが、反映するものと違う")
        expect(bool(rehearsal.get("new_commit")) and not git(
            "diff", "--name-only", f"{rehearsal.get('new_commit')}..{facts['feature_head']}", "--", "backend/alembic",
            "backend/entrypoint.sh").splitlines(), "戻し方の予行の後に、移行のファイル・起動の手順が変わっている")
    else:
        problems.append("戻し方の予行の記録が無い（rollback_rehearsal.py）")
    deps = sorted(name for name in touched if name in ("backend/requirements.txt", "backend/constraints.txt",
                                                        "backend/Dockerfile", "backend/entrypoint.sh",
                                                        "frontend/package.json", "frontend/package-lock.json",
                                                        "docker-compose.dev.yml"))
    facts["dependency_files_changed"] = deps
    expect(not deps, "依存・起動の定義が変わっている（イメージの入替が要る。この手順の想定外）")

    # 検証の証跡（最終の commit の全体試験・画面の確認）
    full = HERE / "test-runs" / f"backend-{arguments.full_label}-result.json"
    if full.exists():
        result = json.loads(full.read_text())
        facts["full_tests"] = {"exit_code": result.get("exit_code"), "git_head": result.get("git_head"),
                               "test_suites": result.get("test_suites")}
        expect(result.get("exit_code") == 0, "最終の全体試験が終了 0 ではない")
        # 試験した commit と反映する commit の間で backend が変わっていないこと（記録の commit は後から足せる）
        backend_changes = git("diff", "--name-only", f"{result.get('git_head')}..{facts['feature_head']}",
                              "--", "backend").splitlines() if result.get("git_head") else ["(git_head なし)"]
        facts["backend_changed_since_full_tests"] = backend_changes
        expect(not backend_changes, "全体試験の後に backend が変わっている")
        expect(all(result.get(k) for k in ("frozen_unchanged", "current_matches_fixed", "owned_services_removed")),
               "全体試験の整合の印がそろっていない")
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
    facts["schema"] = schema()
    expect(facts["schema"] == OLD_SCHEMA, "DB の移行の版が想定（反映の前の版）と違う")
    expect(new_columns() == [], "足す列が、もう DB にある")
    expect(not new_index_present(), "足す索引が、もう DB にある")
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

    # その退避の複製で、今の版と反映する版を比べた記録（数量が出るかどうかを決める項目と数量が変わらないこと）
    if GATE_DIFF.exists() and fresh:
        diff = json.loads(GATE_DIFF.read_text())
        facts["gate_diff"] = {key: diff.get(key) for key in (
            "dump_sha256", "members", "member_gate_changed", "member_state_changed_by_reading_mode",
            "calculation_details", "calculation_details_changed", "calculation_totals_changed_projects",
            "member_other_fields_changed", "http_status_changed_projects", "same_data_for_both", "skipped_projects")}
        facts["gate_diff"]["commits"] = [diff.get("a", {}).get("commit"), diff.get("b", {}).get("commit")]
        expect(diff.get("dump_sha256") == hashlib.sha256(fresh[-1].read_bytes()).hexdigest(),
               "比べた記録が、直前の退避のものではない（gate_diff.py を直前の退避でやり直す）")
        expect(diff.get("same_data_for_both") is True, "比べた 2 つの版が同じデータを読んでいない")
        # 反映の後の DB の版は、反映する版を控えの複製で起こした時の版（＝反映する版の移行をすべて通した版）
        facts["new_schema"] = diff.get("b", {}).get("alembic")
        expect(diff.get("a", {}).get("alembic") == OLD_SCHEMA, "比べた元の版の DB の版が、今の公開の版ではない")
        expect(bool(facts["new_schema"]) and facts["new_schema"] != OLD_SCHEMA, "反映する版で DB の版が上がっていない")
        expect(diff.get("members_with_face_classes_in_b") == 0, "移行の直後に、区分の入った部材がある")
        expect(diff.get("a", {}).get("commit") == facts["live_head"], "比べた元の版が、今の公開の版ではない")
        compared = diff.get("b", {}).get("commit")
        expect(bool(compared) and not git("diff", "--name-only", f"{compared}..{facts['feature_head']}",
                                          "--", "backend").splitlines(),
               "比べた後に backend が変わっている")
        expect(diff.get("member_gate_changed") == 0, "数量が出るかどうかを決める項目が変わる部材がある")
        # 符号の一覧を使う読取で読んだ部材だけ、未解決の項目の確かめ方が変わる（それ以外は変わってはいけない）
        other_modes = {mode: count for mode, count in (diff.get("member_state_changed_by_reading_mode") or {}).items()
                       if mode != "label"}
        expect(not other_modes, f"従来の読み方・手入力の部材の状態が変わる: {other_modes}")
        expect(diff.get("calculation_details_changed") == 0 and diff.get("calculation_totals_changed_projects") == 0,
               "数量の読み出しが変わる")
        expect(diff.get("member_other_fields_changed") == 0 and diff.get("http_status_changed_projects") == 0,
               "部材の読み出しのほかの項目・応答が変わる")
    else:
        problems.append("直前の退避の複製で今の版と反映する版を比べた記録が無い（gate_diff.py）")

    facts["stale_projects_before"] = int(query(
        "SELECT count(*) FROM projects WHERE calculation_stale_at IS NOT NULL"))
    facts["quantities_before"] = quantity_summary()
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


def rollback_backend(report):
    """反映の前へ戻す。処理担当 → API を止め、コードを戻して起こす。

    DB の移行が済んでいた時は、移行のファイルだけを本体の作業ツリーに残す。残さないと、前の版の entrypoint の
    `alembic upgrade head` が DB の版を知らずに落ち、API も処理担当も起動しない（rollback_rehearsal.py で確かめた）。
    前の版のコードは足した列を読まないので、列が残っていても動く（同じ予行で、既にある案件の読み出しが変わらない
    ことを確かめた）。起動できたら、足した列に値が無いことを確かめて DB を前の版へ下げ、残したファイルを外す。
    値がある時は下げない（下げると消える。人が判断する）
    """
    info = report.setdefault("rollback", {})
    files = report.get("preflight", {}).get("schema_files_added") or []
    try:
        for name in ("backend", "celery-worker"):
            subprocess.run(DC + ["stop", name], capture_output=True, text=True, cwd=ROOT)
        info["schema_at_rollback"] = schema()
        migrated = info["schema_at_rollback"] != OLD_SCHEMA
        # 残すファイルの中身は、戻す前に枝から読む（git show は末尾の改行を落とすので、書く時に足す）
        kept = {name: git("show", f"{FEATURE_BRANCH}:{name}") for name in files} if migrated else {}
        git("reset", "--keep", BASE_COMMIT)
        info["head"] = git("rev-parse", "HEAD")
        for name, text in kept.items():
            (ROOT / name).write_text(text + "\n", encoding="utf-8")
        info["kept_migration_files"] = sorted(kept)
        subprocess.run(DC + ["start", "backend"], capture_output=True, text=True, cwd=ROOT)
        info["api_healthy"] = wait(lambda: service("backend")["health"] == "healthy" and ok(LOCAL_API) and ok(LOCAL_PROXY), 240)
        subprocess.run(DC + ["start", "celery-worker"], capture_output=True, text=True, cwd=ROOT)
        info["worker_pong"] = wait(lambda: "pong" in command(PING, timeout=15), 150)
        report["rollback_healthy"] = bool(info["api_healthy"] and info["worker_pong"])
    except Exception as error:  # noqa: BLE001
        info["error"] = f"{type(error).__name__}: {error}"
        report["rollback_healthy"] = False
    if report.get("rollback_healthy") and info.get("kept_migration_files"):
        # 前の版が動いている状態で、DB を前の版へ下げる（失敗しても、動いている状態はそのまま）
        try:
            info["class_values_before_downgrade"] = class_values()
            if info["class_values_before_downgrade"] == 0:
                down = subprocess.run(["docker", "exec", "formwork-backend-dev", "alembic", "downgrade", OLD_SCHEMA],
                                      capture_output=True, text=True, timeout=300)
                info["downgrade"] = {"exit_code": down.returncode, "output_tail": (down.stdout + down.stderr)[-400:]}
                info["schema_after_downgrade"] = schema()
                if (down.returncode == 0 and info["schema_after_downgrade"] == OLD_SCHEMA and new_columns() == []
                        and not new_index_present()):
                    for name in info["kept_migration_files"]:
                        (ROOT / name).unlink()
                    info["kept_migration_files_removed"] = True
                    info["still_healthy_after_downgrade"] = ok(LOCAL_API) and ok(LOCAL_PROXY)
            else:
                info["downgrade_skipped"] = "足した列に値がある（下げると消える）。人が判断する"
        except Exception as error:  # noqa: BLE001
            info["downgrade_error"] = f"{type(error).__name__}: {error}"
    if not report.get("rollback_healthy"):
        versions = " ".join(f"{FEATURE_BRANCH}:{name}" for name in files)
        report["manual_recovery"] = (
            f"git -C {ROOT} reset --keep {BASE_COMMIT}; "
            f"（DB の版が {OLD_SCHEMA} でない時は、移行のファイルを残す: git -C {ROOT} show <{versions}> を "
            f"{ROOT}/{VERSIONS}/ の同じ名前へ書く）; "
            f"docker compose -f {ROOT}/docker-compose.dev.yml start backend && "
            f"docker compose -f {ROOT}/docker-compose.dev.yml start celery-worker")


def apply(report, arguments):
    avoid_watchdog_window()
    assert only_live_containers(), "compose のラベルが付いた余分なコンテナがある"
    new_schema = report["preflight"]["new_schema"]
    report["saved_logs"] = [save_private_log("formwork-backend-dev", "backend-before-deploy.log"),
                            save_private_log("formwork-celery-dev", "worker-before-deploy.log")]
    keep = identity(("db", "redis", "ngrok", "frontend"))
    started = time.monotonic()
    # 1. API → 処理担当の順に止める（API が止まれば新しい依頼は来ない）
    dc("stop", "backend", report=report, step="stop-backend")
    try:
        queue = queue_state()
    except Exception:
        # 待ちの数を読めなかった時は、何も変えずに API を起こして中止する（止めたままにしない）
        dc("start", "backend", report=report, step="restart-backend-abort")
        raise
    report["queue_after_api_stop"] = queue
    if queue["queued"] or queue["unacked"] or queue["db_tasks"]:
        dc("start", "backend", report=report, step="restart-backend-abort")
        raise RuntimeError("API を止めた時点で依頼が残っていた（処理担当は止めずに中止）")
    # 2. 早送りで統合（ここで bind mount の中身が新しいコードになる）。ここから先は、何が起きても戻して起こす
    try:
        dc("stop", "celery-worker", report=report, step="stop-worker")
        # 止めた後の数量の要約（この後、移行と起動をはさんで同じことを確かめる）
        report["quantities_while_stopped"] = quantity_summary()
        git("merge", "--ff-only", FEATURE_BRANCH)
        report["live_head_after"] = git("rev-parse", "HEAD")
        assert report["live_head_after"] == report["preflight"]["feature_head"], "統合後の HEAD が想定と違う"
        assert tree_hashes(ROOT) == tree_hashes(WORKTREE), "本体の backend が作業ブランチと一致しない"
        # 3. API を先に起こす（起動時の alembic upgrade head が DB の移行を実行する）。健全になって、DB の版と
        #    足した列を確かめてから、処理担当を起こす
        dc("start", "backend", report=report, step="start-backend")
        ready = lambda: (service("backend")["health"] == "healthy" and ok(LOCAL_API) and ok(LOCAL_PROXY)
                         and ok(PUBLIC_HEALTH))
        if not wait(ready, 240):
            raise RuntimeError("API が健全にならない")
        report["schema_after_start"] = schema()
        if report["schema_after_start"] != new_schema:
            raise RuntimeError("DB の移行の版が想定と違う")
        if new_columns() != NEW_COLUMNS:
            raise RuntimeError("足した列が DB に無い")
        if not new_index_present():
            raise RuntimeError("足した索引が DB に無い")
        # 移行と起動をはさんで、部材の数・確認済みの数・数量の合計・部材ごとの値の要約・計算根拠の行の数が同じこと
        report["quantities_after_migration"] = quantity_summary()
        if report["quantities_after_migration"] != report["quantities_while_stopped"]:
            raise RuntimeError("移行の前後で、部材の数量の要約が変わった")
        dc("start", "celery-worker", report=report, step="start-worker")
        if not wait(lambda: "pong" in command(PING, timeout=15), 150):
            raise RuntimeError("処理担当が応答しない")
    except Exception:
        report["backend_failure_log"] = save_private_log("formwork-backend-dev", "backend-failure.log", since="10m")
        report["worker_failure_log"] = save_private_log("formwork-celery-dev", "worker-failure.log", since="10m")
        rollback_backend(report)
        raise
    report["api_down_seconds"] = round(time.monotonic() - started, 1)
    actual = identity(("db", "redis", "ngrok", "frontend"))
    assert actual == keep, "触らないサービスが変わった"
    say(step="backend-and-worker", ready=True, api_down_seconds=report["api_down_seconds"])

    # 4. 画面: 検証済みのイメージ ID に :latest を付けて 1 つだけ作り直す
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
        # 新しい裏側と前の画面の組み合わせを残さない（確かめていない組み合わせ）。裏側も戻す
        rollback_backend(report)
        raise
    assert identity(("backend", "celery", "db", "redis", "ngrok")) == keep, "画面の入替で他のサービスが変わった"
    say(step="frontend", ready=True)

    # 数量は変わらないので、要再計算の印は付けない（付いている件数と数量の要約が前後で同じことを事後確認で見る）


def postcheck(report):
    before = report["preflight"]["before"]
    after = {name: service(name) for name in SERVICES}
    report["after"] = after
    checks = {}
    report["schema_after"] = schema()
    checks["schema_is_new_version"] = report["schema_after"] == report["preflight"]["new_schema"]
    checks["new_columns_present"] = new_columns() == NEW_COLUMNS
    checks["new_index_present"] = new_index_present()
    report["class_values_after"] = class_values()
    checks["no_class_values_yet"] = report["class_values_after"] == 0
    # 部材の数・確認済みの数・数量の合計・部材ごとの値の要約・計算根拠の行の数が、止めた時点と、移行の直後とで同じ
    # （移行は値を変えない。反映の中で比べ済み。ここでは記録を見るだけ: この後に利用者が変えた分を誤って数えない）
    stopped, migrated = report.get("quantities_while_stopped"), report.get("quantities_after_migration")
    checks["quantities_unchanged_by_migration"] = stopped is not None and stopped == migrated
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
    checks["worker_queue_and_tasks"] = state["queues"] == ["celery"] and state["registered"] == sorted(TASKS)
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
        and item["keeps_going_after_one_failed_member"]
        and item["member_has_face_classes"] and item["face_class_parts"] for item in parts.values())
    # 積算式のソースの指紋の守り: 外れていると、孤立した直方体の数量の照合（AI の局所試験など）が数量を出さない
    checks["calculation_source_fingerprint_current"] = all(
        item["calculation_source_fingerprint_current"] for item in parts.values())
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
    parser = argparse.ArgumentParser()
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--backup", action="store_true")
    action.add_argument("--check", action="store_true")
    action.add_argument("--apply", action="store_true")
    parser.add_argument("--frontend-image", help="実画面で確かめた画面のイメージ ID（sha256:...）")
    parser.add_argument("--frontend-commit", help="その画面のイメージを作った commit")
    parser.add_argument("--full-label", default="final-full", help="最終の全体試験の記録のラベル")
    parser.add_argument("--ignore-activity", action="store_true")
    arguments = parser.parse_args()
    if arguments.backup:
        say(backup=backup())
        return
    report = {"started_at_utc": now(), "mode": "check" if arguments.check else "apply", "steps": [],
              "order": ["stop backend", "stop celery-worker", "merge --ff-only", "start backend (alembic upgrade head)",
                        "start celery-worker", "frontend image"],
              "authorization": "計画 docs/plans/2026-11-11-real-reading-plan.md の追記 3 の確認 A・B"
                               "（確認 2・3 の公開環境への反映。DB の移行＝ members の 2 列と計算根拠の表の索引を含む。"
                               "2026-11-12 00:42 JST 翔さん承認・plan mode）"}
    target = HERE / ("deploy-face-classes-preflight.json" if arguments.check else "deploy-face-classes-result.json")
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
