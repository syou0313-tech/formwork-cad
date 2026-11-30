#!/usr/bin/env python3
"""C7 本体への統合と公開環境への反映（2026-11-21・翔さんの許可の後・秘書室が実行）。

土台: 作業の枝の docs/verification/2026-11-11-quantity-options/deploy.py の確かめの部品をそのまま使う。
手順は案件の AGENTS.md「コードだけの反映」と、準備の 1 枚 docs/verification/c7-deploy-prep/README.md のとおり。
  python3 c7_deploy.py --check      読むだけ（事前の確かめ）
  python3 c7_deploy.py --backup     データベースの退避だけ
  python3 c7_deploy.py --apply      反映（利用が無いことを確かめてから止める）
  python3 c7_deploy.py --rollback   戻す（反映の後の確かめが不合格の時。待ち・実行中の依頼が無いことを確かめてから止める）
2026-11-22（C4）: 段ごとに写しを作らず、この 1 本を使う。別の段は --plan <段の deploy-plan.json> --target <反映する commit> を
足す（例 docs/verification/c4-deploy-prep/deploy-plan.json）。省くと C7 の値のまま。
2026-11-25（守りのまとめ）: DB の移行は、plan の MIGRATIONS に名指しした「足しただけのファイル」で、同じ置き場の予行
（rehearsal-result.json）が合格した時だけ通す。API と処理担当を止めた状態でコードと移行を一緒に切り替える（API の起動が移行を
実行し、健全になってから処理担当を起こす）。戻す時は、移行のファイルを残して前の版を起こし、DB を下げてから外す。
"""
import argparse
import importlib.util
import json
import subprocess
import sys
import time
from http.client import HTTPException, HTTPSConnection
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from migration_plan import fingerprint  # noqa: E402

BASE_TOOL = Path("/home/syou/worktrees/formwork-cad/wall-bands/docs/verification/2026-11-11-quantity-options/deploy.py")
spec = importlib.util.spec_from_file_location("deploy_base", BASE_TOOL)
D = importlib.util.module_from_spec(spec)
spec.loader.exec_module(D)

HERE = Path(__file__).resolve().parent
PRIVATE = Path.home() / "backups/formwork-cad/c7-deploy"
D.PRIVATE = PRIVATE
TARGET = "38508202a1ea3c522f96b7fa22229e83520030bc"      # 反映する commit（作業の枝・製品のコードは fa65217 と同じ）
BASE_COMMIT = "dffb187"                                   # 公開中（2026-11-15）
D.BASE_COMMIT = BASE_COMMIT
CODE_SAME_AS = "fa65217"                                  # 全体試験と予行を通した製品のコード
FRONT_SOURCE = "792096f"                                  # 画面のイメージを作った commit
SCHEMA = "20261112_reasons_member_index"
BACKEND_IMAGE = "sha256:e56384681c74acd3b384e06201471cb471d88ff547b14c3d013e01cbd015901b"
OLD_FRONT_ID = "sha256:569aafa6d5ec5d3484a9342a8e756c7b7e7cf9a2d2d5d9d1b5c3f62140a74211"
OLD_FRONT_TAG = "formwork-cad-frontend:after-v19-011354c"
NEW_FRONT_ID = "sha256:120cf13efb7de9738af1da469ed9ab5e63246db16890f8727accb183973f4aa0"
ALGORITHM = "geometry-v20-explained-face-holes"
SERVICES = D.SERVICES
STAGE = "c7"
AUTHORIZATION = "翔さんの許可 2026-11-21（準備の 1 枚 c7-deploy-prep の手順）"
PLAN_KEYS = ("STAGE", "BASE_COMMIT", "CODE_SAME_AS", "FRONT_SOURCE", "SCHEMA", "BACKEND_IMAGE", "OLD_FRONT_ID",
             "OLD_FRONT_TAG", "NEW_FRONT_ID", "ALGORITHM", "AUTHORIZATION")
OPTIONAL_KEYS = ("note", "ALLOWED_SCRIPTS", "MIGRATIONS", "NEW_SCHEMA", "SAME_SQL", "POST_SQL", "MIGRATION_TABLES", "PROBE")
MIGRATIONS = []         # 足す移行のファイル（backend/alembic/versions の下だけ）
NEW_SCHEMA = None       # 移行の後の DB の版（移行が無い段は None＝SCHEMA のまま）
SAME_SQL = []           # [名前, 移行の前の SELECT, 移行の後の SELECT]。2 つの答えが同じであること（予行でも使う）
POST_SQL = []           # [名前, 移行の後の SELECT, 期待する答え]（予行でも使う）
PLAN_DIR = HERE
PLAN = {}
ALLOWED_SCRIPTS = []    # 段の plan が名指しした scripts のファイルだけ（cron が呼ぶ退避など。書いていない変更は止める）


def use_plan(path, target):
    """段の deploy-plan.json の値で、上の C7 の値を置き換える（鍵は PLAN_KEYS と同じ名前。足りない・余分な鍵は止める）"""
    global TARGET, PRIVATE, PLAN_DIR, PLAN
    plan = json.loads(Path(path).read_text())
    missing, extra = set(PLAN_KEYS) - set(plan), set(plan) - set(PLAN_KEYS) - set(OPTIONAL_KEYS)
    assert not missing and not extra, f"plan の鍵が違う: 足りない {sorted(missing)} 余分 {sorted(extra)}"
    module = sys.modules[__name__]
    for key in PLAN_KEYS:
        setattr(module, key, plan[key])
    module.ALLOWED_SCRIPTS = plan.get("ALLOWED_SCRIPTS", [])
    for key in ("MIGRATIONS", "SAME_SQL", "POST_SQL"):
        setattr(module, key, plan.get(key, []))
    module.NEW_SCHEMA = plan.get("NEW_SCHEMA")
    assert bool(MIGRATIONS) == bool(NEW_SCHEMA), "MIGRATIONS と NEW_SCHEMA は一緒に書く"
    assert all(item[1].lstrip().lower().startswith("select ") for item in POST_SQL) and all(
        part.lstrip().lower().startswith("select ") for item in SAME_SQL for part in item[1:]), "確かめの SQL は SELECT だけ"
    assert not any(";" in part for item in POST_SQL + SAME_SQL for part in item[1:]), "確かめの SQL は 1 文だけ"
    PLAN_DIR, PLAN = Path(path).resolve().parent, plan
    D.BASE_COMMIT = plan["BASE_COMMIT"]
    # 本体の作業ツリーで解くので、HEAD や枝の名前は公開中の main を指す。commit の名前（hash）で渡す
    assert all(c in "0123456789abcdef" for c in target) and len(target) >= 7, "--target は commit の hash で渡す"
    TARGET = D.git("rev-parse", f"{target}^{{commit}}")
    assert TARGET != D.git("rev-parse", f"{plan['BASE_COMMIT']}^{{commit}}"), "--target が公開中の commit と同じ"
    PRIVATE = Path.home() / f"backups/formwork-cad/{plan['STAGE']}-deploy"
    D.PRIVATE = PRIVATE


def loaded_code(container):
    code = ("import json; from src.db import geometry_hash as g; import src.services.watches as w; "
            "print(json.dumps({'algorithm': [v for v in vars(g).values() if isinstance(v, str) and v.startswith('geometry-v')], "
            "'watch_version': w.WATCH_VERSION}))")
    return json.loads(D.command(["docker", "exec", container, "python", "-c", code]).splitlines()[-1])


def watch_all_projects():
    """公開中の全部の案件で見張りを流し、失敗の数と疑いの数を数える（読むだけ・最後に rollback・名前は書かない）"""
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
    rows = json.loads(D.command(["docker", "exec", "-i", "formwork-backend-dev", "python", "-"], input=code).splitlines()[-1])
    return {"projects": len(rows), "errors": sum(1 for r in rows if r["error"]),
            "suspicions": sum(r["count"] or 0 for r in rows), "unresolved": sum(r["unresolved"] or 0 for r in rows)}


def table_counts():
    names = ("projects", "members", "floors", "drawings", "background_tasks")
    out = {}
    for name in names:
        try:
            out[name] = int(D.query(f"SELECT count(*) FROM {name}"))
        except subprocess.SubprocessError:
            out[name] = None
    return out


def backup():
    PRIVATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = PRIVATE / f"pre-deploy-{time.strftime('%Y%m%d-%H%M%S')}.sql.gz"
    with open(path, "wb") as handle:
        dump = subprocess.Popen(["docker", "exec", "formwork-db-dev", "pg_dump", "-U", "postgres", "-d", "formwork_dev"],
                                stdout=subprocess.PIPE)
        gz = subprocess.run(["gzip", "-c"], stdin=dump.stdout, stdout=handle)
        assert dump.wait() == 0 and gz.returncode == 0, "退避に失敗"
    path.chmod(0o600)
    assert subprocess.run(["gzip", "-t", str(path)]).returncode == 0 and path.stat().st_size > 1024 * 100
    return {"file": path.name, "bytes": path.stat().st_size}


def expected_schema():
    return NEW_SCHEMA or SCHEMA


def migration_problems(added, target_tree, base_commit):
    """名指しした移行を反映してよいか。足しただけのファイルで、同じ backend の中身の予行が合格していること"""
    if not MIGRATIONS:
        return []
    problems = []
    if set(MIGRATIONS) - set(added):
        problems.append("plan の MIGRATIONS に、足したのではないファイルがある")
    try:
        record = json.loads((PLAN_DIR / "rehearsal-result.json").read_text())
    except (OSError, ValueError):
        return problems + ["移行の予行の記録（rehearsal-result.json）が無い"]
    rehearsed = record.get("migration") or {}
    if rehearsed.get("old_commit") != base_commit:
        problems.append("移行の予行の「前の版」が、公開中の版ではない")
    if rehearsed.get("plan_fingerprint") != fingerprint(PLAN, PLAN_DIR):
        problems.append("移行の予行の後に、段の値か試しが変わっている")
    if not (record.get("passed") is True and rehearsed.get("files") == sorted(MIGRATIONS)
            and rehearsed.get("old_schema") == SCHEMA and rehearsed.get("new_schema") == NEW_SCHEMA
            and rehearsed.get("new_backend_tree") == target_tree):
        problems.append("移行の予行が合格していないか、反映する版のものではない")
    return problems


def dirty_files():
    """本体の未コミットの変更（名前の頭を削らないよう、-z の生の出力を読む。名前の変更は新旧の両方）"""
    raw = subprocess.run(["git", "-C", str(D.ROOT), "status", "--porcelain", "-z"], capture_output=True, text=True, check=True).stdout
    out, parts = [], iter(raw.split("\0"))
    for item in parts:
        if item:
            out.append((item[:2], item[3:]))
            if item[0] in "RC":
                out.append((item[:2], next(parts)))
    return out


# tsc と Next が書き換える生成物（追跡されているが、動いている容器は読まない。画面はイメージ・API は backend/ の .py）。
# 2026-11-11 の run_gates.py の GENERATED と同じ扱い。2026-11-30 第 213 回に、本体の tsconfig.tsbuildinfo が
# 12:49 に書き換わっていたため、統合の後の確かめで止まり自動で戻った（API の停止 約 30 秒）ので足した
GENERATED = ("frontend/tsconfig.tsbuildinfo", "frontend/next-env.d.ts")


def live_product_changes():
    """本体の製品のコード（backend・frontend・scripts）の未コミットの変更。生成物は除く"""
    return [name for _, name in dirty_files()
            if name.startswith(("backend/", "frontend/", "scripts/")) and name not in GENERATED]


def blocked_files(touched, allowed_scripts, allowed_migrations=()):
    """この手順で反映しないファイル（DB の移行・依存・起動の定義・scripts）。scripts と移行は plan が名指しした物だけ通す"""
    assert all(name.startswith("scripts/") for name in allowed_scripts), "ALLOWED_SCRIPTS は scripts/ のファイルだけ"
    assert all(name.startswith("backend/alembic/versions/") and name.endswith(".py") and ".." not in name
               for name in allowed_migrations), "MIGRATIONS は backend/alembic/versions/ の .py だけ"
    return sorted(name for name in touched if name not in allowed_scripts and name not in allowed_migrations and (
        name.startswith("backend/alembic/") or name.startswith("scripts/") or name in (
            "backend/requirements.txt", "backend/constraints.txt", "backend/Dockerfile", "backend/entrypoint.sh",
            "frontend/package.json", "frontend/package-lock.json", "frontend/Dockerfile", "docker-compose.dev.yml")))


def preflight(ignore_activity=False):
    problems, facts = [], {}

    def expect(condition, message):
        if not condition:
            problems.append(message)

    git = D.git
    facts["live_branch"] = git("branch", "--show-current")
    expect(facts["live_branch"] == "main", "本体の作業ツリーの branch が main ではない")
    facts["live_head"] = git("rev-parse", "HEAD")
    expect(facts["live_head"] == git("rev-parse", BASE_COMMIT), f"本体の HEAD が {BASE_COMMIT} ではない")
    expect(git("merge-base", "HEAD", TARGET) == facts["live_head"], "早送りで統合できない")
    dirty = dirty_files()
    facts["live_dirty"] = [" ".join(item) for item in dirty]
    touched = set(git("diff", "--name-only", f"{BASE_COMMIT}..{TARGET}").splitlines())
    expect(not [name for _, name in dirty if name in touched], "未コミットの変更が、統合で書き換わるファイルにある")
    facts["live_product_changes"] = live_product_changes()
    expect(not facts["live_product_changes"], "本体の製品のコードに未コミットの変更がある（統合の後の確かめで止まる）")
    facts["changed_files"] = len(touched)
    blocked = blocked_files(touched, ALLOWED_SCRIPTS, MIGRATIONS)
    added = git("diff", "--name-only", "--diff-filter=A", f"{BASE_COMMIT}..{TARGET}").splitlines()
    problems += migration_problems(added, git("rev-parse", f"{TARGET}:backend"),
                                   git("rev-parse", f"{BASE_COMMIT}^{{commit}}"))
    facts["allowed_scripts_changed"] = sorted(touched & set(ALLOWED_SCRIPTS))
    expect(facts["allowed_scripts_changed"] == sorted(ALLOWED_SCRIPTS), "plan の ALLOWED_SCRIPTS に、変わっていないファイルがある")
    facts["schema_dependency_compose_files_changed"] = blocked
    expect(not blocked, "移行・依存・起動の定義・scripts が変わっている（この手順の想定外）")
    facts["product_code_changed_since_tests"] = git("diff", "--name-only", f"{CODE_SAME_AS}..{TARGET}", "--",
                                                    "backend", "frontend", "scripts").splitlines()
    expect(not facts["product_code_changed_since_tests"], "全体試験と予行の後に製品のコードが変わっている")
    facts["frontend_changed_since_image"] = git("diff", "--name-only", f"{FRONT_SOURCE}..{TARGET}", "--", "frontend").splitlines()
    expect(not facts["frontend_changed_since_image"], "画面のイメージを作った後に frontend が変わっている")
    try:
        config = json.loads(D.command(["docker", "image", "inspect", NEW_FRONT_ID, "--format", "{{json .Config}}"]))
        expect("com.docker.compose.project" not in (config.get("Labels") or {}), "新しい画面のイメージに compose のラベルがある")
    except subprocess.SubprocessError:
        problems.append("新しい画面のイメージが無い")
    expect(D.image_id(OLD_FRONT_TAG) == OLD_FRONT_ID, "戻し先の画面のタグが想定と違う")
    expect(D.only_live_containers(), "公開の 6 つ以外に compose のラベルの付いた入れ物がある")
    facts["schema"] = D.query("SELECT version_num FROM alembic_version")
    expect(facts["schema"] == SCHEMA, "データベースの版が想定と違う")
    facts["queue"] = D.queue_state()
    expect(facts["queue"]["queued"] == 0 and facts["queue"]["unacked"] == 0 and facts["queue"]["db_tasks"] == 0,
           "処理担当に待ち・実行中の依頼がある")
    before = facts["before"] = {name: D.service(name) for name in SERVICES}
    expect(all(before[name]["running"] for name in SERVICES), "動いていない入れ物がある")
    expect(before["backend"]["health"] == "healthy", "API が健全ではない")
    expect(before["backend"]["image"] == BACKEND_IMAGE and before["celery"]["image"] == BACKEND_IMAGE, "API・処理担当のイメージが想定と違う")
    expect(before["frontend"]["image"] == OLD_FRONT_ID, "画面のイメージが想定と違う")
    for name, url in (("api", D.LOCAL_API), ("proxy", D.LOCAL_PROXY), ("public", D.PUBLIC_HEALTH)):
        try:
            expect(D.ok(url), f"{name} の応答が 200 ではない")
        except (OSError, ValueError):
            problems.append(f"{name} に届かない")
    facts["credential_hashes"] = D.fingerprints("formwork-backend-dev")
    facts["runtime_settings_before"] = D.runtime_settings("formwork-backend-dev")
    facts["celery_before"] = D.celery_state()
    expect(facts["celery_before"]["active"] == facts["celery_before"]["reserved"] == facts["celery_before"]["scheduled"] == 0,
           "処理担当が仕事中")
    facts["loaded_code_before"] = loaded_code("formwork-backend-dev")
    facts["table_counts_before"] = table_counts()
    try:
        facts["watch_before"] = watch_all_projects()
    except Exception as error:  # noqa: BLE001  前の版で数えられなくても前提ではない
        facts["watch_before"] = {"error": f"{type(error).__name__}"}
    dumps = sorted(PRIVATE.glob("pre-deploy-*.sql.gz")) if PRIVATE.exists() else []
    fresh = [p for p in dumps if time.time() - p.stat().st_mtime < 3600 and p.stat().st_size > 1024 * 100]
    facts["fresh_backup"] = fresh[-1].name if fresh else None
    expect(bool(fresh), "1 時間以内のデータベースの退避が無い")
    facts["api_requests_last_10_minutes"] = D.recent_api_requests(10)
    if not ignore_activity:
        expect(facts["api_requests_last_10_minutes"] == 0, "直近 10 分に利用がある")
    minute = time.localtime()
    expect(not (minute.tm_hour == 11 and minute.tm_min >= 56) and not (minute.tm_hour == 12 and minute.tm_min <= 4),
           "毎日 12:00 の定時の退避の前後（11:56〜12:04）は止めない")
    facts["problems"] = problems
    return facts


def rollback_code(report):
    """止めてから前の版へ戻す。移行が済んでいた時は、移行のファイルだけ残して前の版を起こし（残さないと前の版の入口の
    `alembic upgrade head` が DB の版を知らずに落ちる）、DB を下げてから、残したファイルを外す。
    コードを戻せなかった時は、止めたままにせず、今の版（今の DB の版と合う）を起こす"""
    info = report.setdefault("rollback", {})
    kept, reset = {}, False
    try:
        info["started_before"] = {n: D.service(n)["started_at"] for n in ("backend", "celery")}
        for name in ("backend", "celery-worker"):
            D.dc("stop", name, report=report, step="rollback-stop-" + name)
        info["schema_at_rollback"] = D.query("SELECT version_num FROM alembic_version")
        if info["schema_at_rollback"] != SCHEMA:
            assert MIGRATIONS, "DB の版が想定と違う"
            kept = {name: subprocess.run(["git", "-C", str(D.ROOT), "show", f"{TARGET}:{name}"], capture_output=True,
                                         check=True).stdout for name in MIGRATIONS}
        D.git("reset", "--keep", BASE_COMMIT)
        reset = True
        report["rollback_head"] = D.git("rev-parse", "HEAD")
        for name, body in kept.items():
            (Path(D.ROOT) / name).write_bytes(body)
        info["kept_migration_files"] = sorted(kept)
        D.dc("start", "backend", report=report, step="rollback-start-backend")
        info["api_healthy"] = D.wait(lambda: D.service("backend")["health"] == "healthy" and D.ok(D.LOCAL_API)
                                     and D.ok(D.LOCAL_PROXY), 240)
        if kept and info["api_healthy"]:
            down = subprocess.run(["docker", "exec", "formwork-backend-dev", "timeout", "120", "alembic", "downgrade", SCHEMA],
                                  capture_output=True, text=True, timeout=180)
            info["downgrade"] = {"exit_code": down.returncode, "output_tail": (down.stdout + down.stderr)[-400:]}
            info["schema_after_downgrade"] = D.query("SELECT version_num FROM alembic_version")
            if down.returncode == 0 and info["schema_after_downgrade"] == SCHEMA:
                for name in kept:
                    (Path(D.ROOT) / name).unlink()
                info["kept_migration_files_removed"] = True
    except Exception as error:  # noqa: BLE001
        info["error"] = f"{type(error).__name__}: {error}"
        if not reset:
            subprocess.run(D.DC + ["start", "backend"], capture_output=True, text=True, cwd=D.ROOT)
            info["restarted_without_reset"] = True
    # 処理担当の入口も移行を流すので、DB を下げてファイルを外した後に起こす（先に起こすと上げ直すことがある）
    subprocess.run(D.DC + ["start", "celery-worker"], capture_output=True, text=True, cwd=D.ROOT)
    try:
        info["worker_pong"] = D.wait(lambda: "pong" in D.command(D.PING, timeout=15), 150)
        info["restarted"] = all(D.service(n)["started_at"] != at for n, at in info["started_before"].items())
        report["rollback_healthy"] = bool(reset and "error" not in info and info["api_healthy"] and info["worker_pong"]
                                          and info["restarted"] and D.ok(D.LOCAL_API) and D.ok(D.LOCAL_PROXY)
                                          and (not kept or info.get("kept_migration_files_removed")))
    except Exception as error:  # noqa: BLE001
        info.setdefault("error", f"{type(error).__name__}: {error}")
        report["rollback_healthy"] = False
    if not report["rollback_healthy"]:
        report["manual_recovery"] = ("準備の 1 枚の「戻し方」を人が続ける。DB の版が " + SCHEMA + " でない間は、"
                                     "移行のファイルを本体の backend/alembic/versions/ に残す: " + ", ".join(MIGRATIONS))


def rollback_all(report):
    """反映の後の確かめが不合格の時に、画面とコードと DB を前の版へ戻す（退避の復元はしない）。
    不良の版の上の操作が続くと戻せなくなるので、直近の利用は数えるだけで止めない。待ち・実行中の依頼がある時は止まる"""
    assert D.only_live_containers()
    assert D.git("rev-parse", "HEAD") == TARGET, "本体が、戻す対象の版ではない"
    touched = set(D.git("diff", "--name-only", f"{BASE_COMMIT}..{TARGET}").splitlines())
    assert not [name for _, name in dirty_files() if name in touched], "未コミットの変更が、戻しで書き換わるファイルにある"
    report["api_requests_last_10_minutes"] = D.recent_api_requests(10)
    queue = D.queue_state()
    assert not (queue["queued"] or queue["unacked"] or queue["db_tasks"]), "処理担当に待ち・実行中の依頼がある"
    assert D.image_id(OLD_FRONT_TAG) == OLD_FRONT_ID, "戻し先の画面のタグが想定と違う"
    rollback_code(report)
    assert report["rollback_healthy"], "コードと DB の戻しが終わっていない（画面は替えていない）"
    D.command(["docker", "tag", OLD_FRONT_TAG, "formwork-cad-frontend:latest"])
    D.dc("up", "-d", "--no-deps", "--no-build", "frontend", report=report, step="rollback-frontend")
    report["frontend_rollback_ok"] = D.wait(lambda: D.service("frontend")["image"] == OLD_FRONT_ID and D.login_ok()
                                            and D.ok(D.LOCAL_PROXY), 150)
    assert report["frontend_rollback_ok"], "画面の戻しが終わっていない"


def apply(report):
    D.avoid_watchdog_window()
    assert D.only_live_containers()
    assert D.recent_api_requests(10) == 0, "止める直前に利用があった"
    report["saved_logs"] = [D.save_private_log("formwork-backend-dev", "backend-before-deploy.log"),
                            D.save_private_log("formwork-celery-dev", "worker-before-deploy.log")]
    keep = D.identity(("db", "redis", "ngrok", "frontend"))
    started = time.monotonic()
    D.dc("stop", "backend", report=report, step="stop-backend")
    queue = D.queue_state()
    report["queue_after_api_stop"] = queue
    if queue["queued"] or queue["unacked"] or queue["db_tasks"]:
        D.dc("start", "backend", report=report, step="restart-backend-abort")
        raise RuntimeError("API を止めた時点で依頼が残っていた（処理担当は止めずに中止）")
    D.dc("stop", "celery-worker", report=report, step="stop-worker")
    try:
        report["same_sql_before"] = {name: D.query(before) for name, before, _ in SAME_SQL}
        D.git("merge", "--ff-only", TARGET)
        report["live_head_after"] = D.git("rev-parse", "HEAD")
        assert report["live_head_after"] == TARGET, "統合後の HEAD が想定と違う"
        assert not live_product_changes(), "本体の製品のコードが commit と一致しない"
        if MIGRATIONS:
            # 移行は API の起動（入口の alembic upgrade head）が行う。健全になってから処理担当を起こす
            D.dc("start", "backend", report=report, step="start-backend-migrate")
            if not D.wait(lambda: D.service("backend")["health"] == "healthy", 240):
                raise RuntimeError("移行の後の API が健全にならない")
            report["schema_after_migration"] = D.query("SELECT version_num FROM alembic_version")
            report["same_sql_after"] = {name: D.query(after) for name, _, after in SAME_SQL}
        D.dc("start", "celery-worker", report=report, step="start-worker")
        if not D.wait(lambda: "pong" in D.command(D.PING, timeout=15), 150):
            raise RuntimeError("処理担当が応答しない")
        D.dc("start", "backend", report=report, step="start-backend")
        ready = lambda: (D.service("backend")["health"] == "healthy" and D.ok(D.LOCAL_API) and D.ok(D.LOCAL_PROXY)
                         and D.ok(D.PUBLIC_HEALTH))
        if not D.wait(ready, 180):
            raise RuntimeError("API が健全にならない")
        if D.query("SELECT version_num FROM alembic_version") != expected_schema():
            raise RuntimeError("データベースの版が想定と違う")
        loaded = {name: loaded_code("formwork-" + name + "-dev") for name in ("backend", "celery")}
        report["loaded_code_after"] = loaded
        if not all(ALGORITHM in item["algorithm"] for item in loaded.values()):
            raise RuntimeError("新しい計算の版が読み込まれていない")
    except Exception:
        report["backend_failure_log"] = D.save_private_log("formwork-backend-dev", "backend-failure.log", since="10m")
        report["worker_failure_log"] = D.save_private_log("formwork-celery-dev", "worker-failure.log", since="10m")
        rollback_code(report)
        raise
    report["api_down_seconds"] = round(time.monotonic() - started, 1)
    assert D.identity(("db", "redis", "ngrok", "frontend")) == keep, "触らない入れ物が変わった"
    D.say(step="backend-and-worker", ready=True, api_down_seconds=report["api_down_seconds"])

    keep = D.identity(("backend", "celery", "db", "redis", "ngrok"))
    D.command(["docker", "tag", NEW_FRONT_ID, "formwork-cad-frontend:latest"])
    assert D.image_id("formwork-cad-frontend:latest") == NEW_FRONT_ID
    try:
        D.dc("up", "-d", "--no-deps", "--no-build", "frontend", report=report, step="replace-frontend")
        ready = lambda: (D.service("frontend")["image"] == NEW_FRONT_ID and D.login_ok() and D.ok(D.LOCAL_PROXY)
                         and D.ok(D.PUBLIC_HEALTH))
        if not D.wait(ready, 150):
            raise RuntimeError("新しい画面がログイン画面と中継を返さない")
    except Exception:
        report["frontend_failure_log"] = D.save_private_log("formwork-frontend-dev", "frontend-failure.log", since="10m")
        D.command(["docker", "tag", OLD_FRONT_TAG, "formwork-cad-frontend:latest"])
        subprocess.run(D.DC + ["up", "-d", "--no-deps", "--no-build", "frontend"], capture_output=True, text=True, cwd=D.ROOT)
        report["frontend_rollback_ok"] = D.wait(lambda: D.login_ok() and D.ok(D.LOCAL_PROXY), 150)
        raise
    assert D.identity(("backend", "celery", "db", "redis", "ngrok")) == keep, "画面の入替でほかの入れ物が変わった"
    D.say(step="frontend", ready=True)


def public_security_headers(url, statuses):
    """公開入口へ HEAD。転送を追わず、Cookie 等は報告へ残さない。"""
    expected = {
        "strict-transport-security": "max-age=31536000",
        "x-content-type-options": "nosniff",
        "x-frame-options": "DENY",
        "referrer-policy": "strict-origin-when-cross-origin",
    }
    connection = None
    try:
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("HTTPS URL required")
        connection = HTTPSConnection(parsed.hostname, parsed.port or 443, timeout=25)
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query
        connection.request("HEAD", path, headers={"ngrok-skip-browser-warning": "true"})
        response = connection.getresponse()
        headers = {}
        for key, value in response.getheaders():
            key = key.lower()
            if key in {*expected, "x-powered-by", "allow"}:
                headers.setdefault(key, []).append(value)
        # FastAPI の GET 専用経路は HEAD に 405 を返す。GET の健全性は別項目で検査済み。
        allowed = response.status != 405 or "GET" in ",".join(headers.get("allow", [])).replace(" ", "").split(",")
        return {"status": response.status, "headers": headers,
                "ok": response.status in statuses and allowed and "x-powered-by" not in headers
                and all(headers.get(key) == [value] for key, value in expected.items())}
    except (OSError, ValueError, HTTPException) as error:
        return {"ok": False, "error": type(error).__name__}
    finally:
        if connection is not None:
            connection.close()


def postcheck(report):
    pre = report["preflight"]
    before = pre["before"]
    after = report["after"] = {name: D.service(name) for name in SERVICES}
    checks = {}
    checks["schema_as_planned"] = D.query("SELECT version_num FROM alembic_version") == expected_schema()
    if MIGRATIONS:
        report["post_sql"] = {name: D.query(sql) for name, sql, _ in POST_SQL}
        checks["migrated_data_same"] = (set(report["same_sql_after"]) == {name for name, _, _ in SAME_SQL}
                                        and report["same_sql_before"] == report["same_sql_after"])
        checks["post_sql_as_planned"] = all(report["post_sql"][name] == expected for name, _, expected in POST_SQL)
    keep = lambda item: {k: item[k] for k in ("id", "image", "started_at")}
    checks["db_redis_ngrok_unchanged"] = all(keep(before[n]) == keep(after[n]) for n in ("db", "redis", "ngrok"))
    checks["api_and_worker_same_container_and_image"] = all(
        after[n]["id"] == before[n]["id"] and after[n]["image"] == BACKEND_IMAGE for n in ("backend", "celery"))
    checks["frontend_on_verified_image"] = after["frontend"]["image"] == NEW_FRONT_ID
    checks["no_restart_loops"] = all(after[n]["running"] and not after[n]["restarting"] for n in ("backend", "celery", "frontend"))
    checks["only_live_containers"] = D.only_live_containers()
    checks["credentials_and_endpoints_unchanged"] = all(
        D.fingerprints("formwork-" + n + "-dev") == pre["credential_hashes"] for n in ("backend", "celery"))
    checks["runtime_settings_unchanged"] = all(
        D.runtime_settings("formwork-" + n + "-dev") == pre["runtime_settings_before"] for n in ("backend", "celery"))
    checks["running_source_is_target"] = (D.git("rev-parse", "HEAD") == TARGET
                                          and not live_product_changes())
    report["health"] = {"backend": D.http(D.LOCAL_API)["status"], "frontend_proxy": D.http(D.LOCAL_PROXY)["status"],
                        "public": D.http(D.PUBLIC_HEALTH)["status"], "login_page": D.login_ok()}
    checks["health_all_200"] = (report["health"]["backend"] == report["health"]["frontend_proxy"]
                                == report["health"]["public"] == 200 and report["health"]["login_page"])
    report["public_security_headers"] = {
        "frontend": public_security_headers(D.PUBLIC_HEALTH.removesuffix("/api/health") + "/login", (200,)),
        "api": public_security_headers(D.PUBLIC_HEALTH, (200, 405)),
    }
    checks["public_security_headers"] = all(item["ok"] for item in report["public_security_headers"].values())
    report["celery"] = state = D.celery_state()
    checks["api_reaches_worker"] = state["nodes"] == 1 and state["pong"]
    checks["worker_tasks_kept"] = set(pre["celery_before"]["registered"]) <= set(state["registered"])
    checks["task_roundtrip"] = state["roundtrip_state"] == "SUCCESS" and state["result_keys_left"] == 0
    report["queue_after"] = D.queue_state()
    checks["idle_after"] = (state["active"] == state["reserved"] == state["scheduled"] == 0
                            and report["queue_after"]["queued"] == 0 and report["queue_after"]["db_tasks"] == 0)
    since = {n: after[n]["started_at"] for n in ("backend", "celery")}
    time.sleep(45)  # 止まった仕事の回収（30 秒ごと）が少なくとも 2 回回ってから記録を読む
    text = {}
    report["log_scan_since_start"] = {}
    for n in ("backend", "celery"):
        item = subprocess.run(["docker", "logs", "--since", since[n], "formwork-" + n + "-dev"], capture_output=True, text=True)
        text[n] = item.stdout + item.stderr
        report["log_scan_since_start"][n] = {
            "exit_code": item.returncode,
            "tracebacks": text[n].count("Traceback (most recent call last)"),
        }
    # 束縛値を含み得るため、記録の本文は報告へ写さず行数だけ残す。
    api_logs = report["log_scan_since_start"]["backend"]
    api_logs["sqlalchemy_engine_lines"] = sum("sqlalchemy.engine" in line for line in text["backend"].splitlines())
    checks["api_sql_logging_disabled"] = api_logs["exit_code"] == 0 and api_logs["sqlalchemy_engine_lines"] == 0
    report["task_recovery"] = {"started": text["celery"].count("停止した仕事の回収を始めます"),
                               "failed": text["celery"].count("停止した仕事の回収に失敗しました"),
                               "interrupted": text["celery"].count("停止した仕事を中断にしました")}
    checks["task_recovery_running"] = (report["task_recovery"]["started"] == 1
                                       and report["task_recovery"]["failed"] == 0)
    report["log_scan_since_start"]["celery"]["ready"] = " ready." in text["celery"]
    checks["logs_clean_since_start"] = (report["log_scan_since_start"]["celery"]["ready"]
                                        and all(v["exit_code"] == 0 and v["tracebacks"] == 0
                                                for v in report["log_scan_since_start"].values()))
    report["table_counts_after"] = table_counts()
    checks["table_counts_unchanged"] = report["table_counts_after"] == pre["table_counts_before"]
    report["watch_after"] = watch_all_projects()
    checks["watch_runs_on_every_project"] = report["watch_after"]["projects"] > 0 and report["watch_after"]["errors"] == 0
    report["checks"] = checks
    assert all(checks.values()), "反映後の確かめに失敗: " + ", ".join(n for n, p in checks.items() if not p)


def strip(report):
    data = json.loads(json.dumps(report))
    (data.get("preflight") or {}).pop("credential_hashes", None)
    return data


def main():
    parser = argparse.ArgumentParser()
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--check", action="store_true")
    action.add_argument("--backup", action="store_true")
    action.add_argument("--apply", action="store_true")
    action.add_argument("--rollback", action="store_true")
    parser.add_argument("--plan", help="段の deploy-plan.json（省くと C7 の値）")
    parser.add_argument("--target", help="反映する commit（--plan と一緒に必須）")
    arguments = parser.parse_args()
    if arguments.plan or arguments.target:
        assert arguments.plan and arguments.target, "--plan と --target は一緒に渡す"
        use_plan(arguments.plan, arguments.target)
    PRIVATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    if arguments.backup:
        print(json.dumps(backup(), ensure_ascii=False))
        return
    if arguments.rollback:
        assert arguments.plan, "--rollback は --plan と --target を渡す"
        report = {"started_at_utc": D.now(), "mode": "rollback", "steps": [], "target": TARGET, "stage": STAGE}
        try:
            rollback_all(report)
        finally:
            report["finished_at_utc"] = D.now()
            target = PRIVATE / f"{STAGE}-rollback.json"
            target.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
            target.chmod(0o600)
            D.say(rollback_healthy=report.get("rollback_healthy"), result=str(target))
        return
    report = {"started_at_utc": D.now(), "mode": "check" if arguments.check else "apply", "steps": [], "target": TARGET,
              "stage": STAGE, "authorization": AUTHORIZATION}
    target = PRIVATE / (f"{STAGE}-preflight.json" if arguments.check else f"{STAGE}-result.json")
    try:
        report["preflight"] = preflight()
        D.say(preflight_problems=report["preflight"]["problems"])
        if arguments.apply:
            assert not report["preflight"]["problems"], "前提がそろっていない"
            apply(report)
            postcheck(report)
        report["exit_code"] = 0 if not report["preflight"]["problems"] else 2
    except Exception as error:
        report["exit_code"] = 1
        report["error"] = f"{type(error).__name__}: {error}"
        raise
    finally:
        report["finished_at_utc"] = D.now()
        target.write_text(json.dumps(strip(report), ensure_ascii=False, indent=2) + "\n")
        target.chmod(0o600)
    D.say(exit_code=report["exit_code"], checks=report.get("checks"), api_down_seconds=report.get("api_down_seconds"), result=str(target))
    raise SystemExit(report["exit_code"])


if __name__ == "__main__":
    main()
