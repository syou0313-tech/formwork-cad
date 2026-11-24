#!/usr/bin/env python3
"""初回の通しの自動試験: 新しい案件 → 基礎伏図 1 枚 → 読み取り → 読取確認 → 積算 → 内訳書（作業指示書 0.4・W1）。

  flock -w 1800 -E 75 ~/.claude/autorun/heavy.lock python3 -I run_first_run.py <commit> [--image <画面のイメージ>]

1. 隔離環境（入れ物 fwfr-*・網は内部）に空の DB を起こし、<commit> の backend と画面を動かす
2. 合成の組織と利用者を 1 人作る（隔離の DB だけ）。図面は make_pdf.py の合成の基礎伏図（顧客の図面は使わない）
3. AI は代役（standin/sitecustomize.py が httpx の口を差し替える。外へは出ない網）。
   1 回目の読み取りは失敗させ、失敗の理由と続きからの再開も通す
4. first_run.mjs が、画面の『次にすること』と取込の窓の主ボタンだけを押して進む（ボタンの文字を決め打ちで探さない）
5. 結果（手数・質問の数・時間・数量）を result.json に、1 行を ../test-history.tsv に残す。写真は
   ~/reports/autorun/formwork-cad/first-run/<日時>/（合成の図面だけなので写してよいが、リポジトリには入れない）
"""
import argparse
import contextlib
import importlib.util
import json
from pathlib import Path
import secrets
import shutil
import subprocess
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
spec = importlib.util.spec_from_file_location("wqcheck", HERE.parent / "2026-11-21-wall-questions-ui/run_check.py")
W = importlib.util.module_from_spec(spec)
spec.loader.exec_module(W)
E = W.E
OUT = Path.home() / "backups/formwork-cad/first-run"
SCRATCH = OUT / "scratch"
PHOTOS = Path.home() / "reports/autorun/formwork-cad/first-run"
WIN_NODE = "/mnt/c/Program Files/nodejs/node.exe"
E.PREFIX = "fwfr-"
E.NET = E.PREFIX + "net"
E.N = {k: E.PREFIX + k for k in ("db", "redis", "api", "worker")}
E.SCRATCH, E.STATE, E.RESULT, E.PRIVATE = SCRATCH, SCRATCH / "state.json", SCRATCH / "engine-result.json", OUT / "engine"
W.OUT, W.SCRATCH = OUT, SCRATCH
W.UI_NAME, W.UI_NET, W.UI_PORT = "fwfr-ui", "fwfr-ui-net", 3849
USER_CODE = r'''
import asyncio, json
from uuid import uuid4
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from src.config import settings
from src.core.security import get_password_hash
from src.db.models import Organization, User
from src.services.settings_service import SettingsService
async def main():
    engine = create_async_engine(settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://"))
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        org = Organization(id=uuid4(), name="First run", slug="first-run")
        db.add(org); await db.flush()
        user = User(id=uuid4(), organization_id=org.id, email=EMAIL_, hashed_password=get_password_hash(PASSWORD_),
                    role="owner", is_active=True)
        db.add(user); await db.flush()
        await SettingsService.set_secret(db, org.id, SettingsService.ai_setting_keys()[0], "synthetic-not-a-key", user.id)
        await db.commit()
    await engine.dispose()
asyncio.run(main())
'''


def win(path):
    return subprocess.run(["wslpath", "-w", str(path)], capture_output=True, text=True, check=True).stdout.strip()


def base(cpus, log_dir):
    args = E.base(cpus)
    return args + ["--mount", f"type=bind,source={HERE / 'standin'},target=/standin,readonly",
                   "--mount", f"type=bind,source={log_dir},target=/standin-log",
                   "-e", "PYTHONPATH=/standin:/app"]


def up(commit, log_dir):
    """run_condition1.up と同じ作り。違いは、写しを戻さず空の DB を alembic から作ることと、AI の代役を挟むこと"""
    existing = E.sh(["docker", "ps", "-a", "--format", "{{.Names}}"]).splitlines()
    assert not [n for n in existing if n in E.own_names()], "fwfr- の入れ物が残っている"
    full = E.sh(["git", "-C", str(ROOT), "rev-parse", f"{commit}^{{commit}}"])
    E.save_state({"commit": full, "public_before": E.public_state(),
                  "image_ids": {E.IMAGE: E.sh(["docker", "image", "inspect", E.IMAGE, "--format", "{{.Id}}"])}})
    src = SCRATCH / "src"
    shutil.rmtree(src, ignore_errors=True)
    src.mkdir(mode=0o700)
    archive = subprocess.run(["git", "-C", str(ROOT), "archive", full, "backend"], capture_output=True, check=True)
    subprocess.run(["tar", "-x", "-C", str(src)], input=archive.stdout, check=True)
    (src / "backend" / "uploads").mkdir(exist_ok=True)
    E.sh(["docker", "network", "create", "--internal", E.NET])
    E.sh(["docker", "run", "-d", "--pull", "never", "--name", E.N["db"], "--network", E.NET, "--cpus", "3", "--shm-size", "256m",
          "-e", "POSTGRES_USER=postgres", "-e", "POSTGRES_PASSWORD=synthetic-only", "-e", "POSTGRES_DB=postgres", E.DB_IMAGE])
    E.guard()
    E.sh(["docker", "run", "-d", "--pull", "never", "--name", E.N["redis"], "--network", E.NET,
          E.REDIS_IMAGE, "redis-server", "--save", "", "--appendonly", "no"])
    E.guard()
    for _ in range(120):
        if subprocess.run(["docker", "exec", E.N["db"], "psql", "-U", "postgres", "-d", "postgres", "-h", "127.0.0.1",
                           "-c", "select 1"], capture_output=True).returncode == 0:
            break
        time.sleep(1)
    time.sleep(2)
    E.sh(["docker", "exec", E.N["db"], "createdb", "-U", "postgres", "-T", "template0", E.DB_NAME])
    E.sh(["docker", "exec", E.N["db"], "psql", "-U", "postgres", "-d", E.DB_NAME, "-qc", "create extension if not exists postgis"])
    E.sh(base("2", log_dir) + ["-d", "--name", E.N["api"], E.IMAGE, "uvicorn", "src.main:app", "--host", "0.0.0.0",
                               "--port", "8000"], timeout=120)
    E.guard()
    url = E.wait_health()
    E.sh(base("3", log_dir) + ["-d", "--name", E.N["worker"], E.IMAGE, "celery", "-A", "src.celery_app:celery_app", "worker",
                               "--loglevel=info", "--concurrency=2"])
    E.guard()
    for _ in range(180):
        logs = subprocess.run(["docker", "logs", E.N["worker"]], capture_output=True, text=True)
        if " ready." in logs.stdout + logs.stderr:
            return url
        time.sleep(1)
    raise RuntimeError("処理担当が起きない")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("commit")
    parser.add_argument("--image")
    args = parser.parse_args()
    commit = E.sh(["git", "-C", str(ROOT), "rev-parse", args.commit])
    SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)
    E.STATE.unlink(missing_ok=True)
    started, stamp = time.monotonic(), time.strftime("%Y-%m-%dT%H:%M:%S")
    out = PHOTOS / f"{stamp.replace(':', '')}-{commit[:7]}"
    out.mkdir(parents=True)
    log_dir = SCRATCH / "standin-log"
    shutil.rmtree(log_dir, ignore_errors=True)
    log_dir.mkdir(mode=0o700)
    uploads = SCRATCH / "uploads"
    shutil.rmtree(uploads, ignore_errors=True)
    uploads.mkdir(mode=0o700)
    E.UPLOADS = uploads
    tag = args.image or W.build_image(commit)[0]
    result = {"commit": commit, "frontend_image": tag, "started": stamp}
    log = open(W.LOGS / "first-run.log", "w")
    try:
        with contextlib.redirect_stdout(log):
            url = up(commit, log_dir)
        pdf = subprocess.run(["docker", "run", "--rm", "--pull", "never", "--network", "none", "--entrypoint", "python",
                              "--mount", f"type=bind,source={HERE},target=/m,readonly", E.IMAGE, "-B", "/m/make_pdf.py"],
                             capture_output=True, check=True).stdout
        (SCRATCH / "foundation-plan.pdf").write_bytes(pdf)
        password, email = secrets.token_urlsafe(18), f"first-run-{secrets.token_hex(4)}@example.invalid"
        E.sh(["docker", "exec", "-i", E.N["api"], "python", "-B", "-"],
             stdin=USER_CODE.replace("EMAIL_", json.dumps(email)).replace("PASSWORD_", json.dumps(password)))
        W.private(SCRATCH / "credentials.json", {"email": email, "password": password})
        assert W.ui_up(tag, url.split("//")[1].split(":")[0]), "画面のコンテナが起きない"
        job = {"origin": f"http://localhost:{W.UI_PORT}", "credentials": win(SCRATCH / "credentials.json"),
               "pdf": win(SCRATCH / "foundation-plan.pdf"), "out": win(out), "fail_flag": win(log_dir / "fail"),
               "playwright": win(ROOT / "frontend/node_modules/playwright-core")}
        W.private(SCRATCH / "job.json", job)
        result["flow_exit"] = subprocess.run(
            ["timeout", "1200", WIN_NODE, win(HERE / "first_run.mjs"), win(SCRATCH / "job.json")],
            stdout=log, stderr=subprocess.STDOUT).returncode
        flow = json.loads((out / "flow.json").read_text())
        result["flow"] = {k: flow.get(k) for k in ("steps", "clicks", "inputs", "failure", "page_errors", "bad_responses", "seen", "seconds")}
        kinds = [json.loads(line)["kind"] for line in (log_dir / "requests.jsonl").read_text().splitlines()]
        result["ai_requests"] = {k: kinds.count(k) for k in sorted(set(kinds))}
        result["db"] = {
            "members": E.psql("select type || ' ' || count(*) from members where not coalesce(is_deleted,false) group by type order by 1").splitlines(),
            "formwork_m2": E.psql("select round(sum(coalesce(formwork_area,0))::numeric,2) from members where not coalesce(is_deleted,false)"),
            "tasks": E.psql("select name ~ '^Calc' as calc, status, result->>'status' from background_tasks order by created_at").splitlines()}
        result["unknown_ai_requests"] = kinds.count("unknown") + kinds.count("refused") + kinds.count("refused-sync")
    except Exception as exc:  # 片付けは必ず行う
        result["error"] = f"{type(exc).__name__}: {exc}"[:600]
        for name in ("api", "worker"):
            logs = subprocess.run(["docker", "logs", "--tail", "40", E.N[name]], capture_output=True, text=True)
            log.write(f"--- {name}\n{logs.stdout}{logs.stderr}\n")
    finally:
        W.sh(["docker", "rm", "-f", W.UI_NAME])
        W.sh(["docker", "network", "rm", W.UI_NET])
        with contextlib.redirect_stdout(log):
            E.down()
        result["cleanup"] = E.load_state().get("down") if E.STATE.exists() else None
        E.STATE.unlink(missing_ok=True)
        (SCRATCH / "credentials.json").unlink(missing_ok=True)
        result["seconds"] = round(time.monotonic() - started, 1)
    ok = not (result.get("error") or result.get("flow_exit") or result.get("unknown_ai_requests"))
    (out / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str))
    if ok:
        (HERE / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str) + "\n")
    clicks = (result.get("flow") or {}).get("clicks")
    with open(ROOT / "docs/verification/test-history.tsv", "a") as handle:
        handle.write("\t".join([stamp, "first-run", commit[:7], "clean", str(int(not ok)), str(result["seconds"]),
                                f"初回の通し clicks={clicks} inputs={(result.get('flow') or {}).get('inputs')}"]) + "\n")
    print(json.dumps({k: result.get(k) for k in ("commit", "flow_exit", "error", "flow", "ai_requests", "db", "seconds")},
                     ensure_ascii=False, indent=1))
    raise SystemExit(int(not ok))


if __name__ == "__main__":
    main()
