#!/usr/bin/env python3
"""基礎伏図 1 枚だけの新しい案件を、画面の案内だけに従って「読み取りの開始」まで進める通し（前と後・2026-11-24）。

  flock -w 1800 -E 75 ~/.claude/autorun/heavy.lock python3 -I run_flow.py <before|after> <commit> [--image <画面のイメージ>]

見た目の改善の道具（../visual-quality/shoot.py）の隔離環境を使う（入れ物の名前 fwvq-・網は内部・外へ出ない）。
新しい案件は、画面の「新規現場作成」から作る。AI の鍵は、隔離した DB の組織にだけ偽の値を入れる（画面の「AI が使えるか」を通す
ため。外へ出ない網なので AI へは何も送られない。頁の判定は図面の図名の文字で決まる）。読み取りは始まった後、AI に届かず失敗する
（失敗した後の案内も写真に撮る）。写真は図面が写るので、リポジトリの外（~/reports/autorun/formwork-cad/import-start/<前後>/）。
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
spec = importlib.util.spec_from_file_location("vqshoot", HERE.parent / "visual-quality/shoot.py")
V = importlib.util.module_from_spec(spec)
spec.loader.exec_module(V)
E, W = V.E, V.W
PHOTOS = Path.home() / "reports/autorun/formwork-cad/import-start"
KEY_CODE = r'''
import asyncio, json
from uuid import UUID
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from src.config import settings
from sqlalchemy import select
from src.db.models import Project, User
from src.services.settings_service import SettingsService
async def main():
    engine = create_async_engine(settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://"))
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        project = await db.get(Project, UUID(PID_))
        user = (await db.scalars(select(User).where(User.email == EMAIL_))).one()
        await SettingsService.set_secret(
            db, project.organization_id, SettingsService.ai_setting_keys()[0], "synthetic-not-a-key", user.id)
        await db.commit()
    await engine.dispose()
asyncio.run(main())
'''


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=["before", "after"])
    parser.add_argument("commit")
    parser.add_argument("--image")
    args = parser.parse_args()
    commit = E.sh(["git", "-C", str(V.ROOT), "rev-parse", args.commit])
    V.SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)
    tag = args.image or W.build_image(commit)[0]
    case = V.CASES["yh"]
    out = PHOTOS / args.stage
    out.mkdir(parents=True, exist_ok=True)
    result = {"stage": args.stage, "commit": commit, "frontend_image": tag, "started": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    E.DUMP, E.P = case["dump"], {"yh": case["pid"]}
    uploads = V.SCRATCH / "uploads"
    if uploads.exists():
        shutil.rmtree(uploads)
    folder = uploads / "drawings" / case["pid"]
    folder.mkdir(mode=0o700, parents=True)
    shutil.copyfile(case["drawing"][0], folder / case["drawing"][1])
    # 取り込む図面: 構造図一式の基礎伏図の 1 頁だけを抜いた PDF（図名の文字で伏図と決まる。イエローハットの頁は図名の文字が
    # 無く AI の判定が要るので、外へ出ない網では「判定できず」になる）
    subprocess.run(["pdfseparate", "-f", "37", "-l", "37", str(V.CASES["gifu"]["drawing"][0]),
                    str(V.SCRATCH / "foundation-plan.pdf")], check=True)
    E.UPLOADS = uploads
    try:
        with open(W.LOGS / f"is-{args.stage}-up.log", "w") as handle, contextlib.redirect_stdout(handle):
            E.up(commit)
        api_ip = E.load_state()["api_url"].split("//")[1].split(":")[0]
        password, email = secrets.token_urlsafe(18), f"ui-check-{secrets.token_hex(4)}@example.invalid"
        code = (W.USER_CODE.replace("PID_", json.dumps(case["pid"])).replace("EMAIL_", json.dumps(email))
                .replace("PASSWORD_", json.dumps(password)))
        E.sh(["docker", "exec", "-i", E.N["api"], "python", "-B", "-"], stdin=code)
        E.sh(["docker", "exec", "-i", E.N["api"], "python", "-B", "-"], stdin=(KEY_CODE.replace("PID_", json.dumps(case["pid"]))
                                                                               .replace("EMAIL_", json.dumps(email))))
        W.private(V.SCRATCH / "credentials.json", {"email": email, "password": password})
        assert W.ui_up(tag, api_ip), "画面のコンテナが起きない"
        job = {"stage": args.stage, "pid": case["pid"], "origin": f"http://localhost:{W.UI_PORT}",
               "credentials": V.win(V.SCRATCH / "credentials.json"), "pdf": V.win(V.SCRATCH / "foundation-plan.pdf"),
               "out": V.win(out), "playwright": V.win(V.ROOT / "frontend/node_modules/playwright-core")}
        W.private(V.SCRATCH / "job.json", job)
        with open(W.LOGS / f"is-{args.stage}-flow.log", "w") as handle:
            result["flow_exit"] = subprocess.run(
                ["timeout", "900", V.WIN_NODE, V.win(HERE / "flow.mjs"), V.win(V.SCRATCH / "job.json")],
                stdout=handle, stderr=subprocess.STDOUT).returncode
        result["import_tasks"] = E.psql("select name ~ '^ai-import-batch' as batch, status, result->>'status' from background_tasks "
                                        "where created_at > now() - interval '1 hour' order by created_at")
    except Exception as exc:  # 片付けは必ず行う
        result["error"] = f"{type(exc).__name__}: {exc}"[:600]
    finally:
        W.sh(["docker", "rm", "-f", W.UI_NAME])
        W.sh(["docker", "network", "rm", W.UI_NET])
        with open(W.LOGS / f"is-{args.stage}-down.log", "w") as handle, contextlib.redirect_stdout(handle):
            E.down()
        if E.STATE.exists():
            result["cleanup"] = E.load_state().get("down")
            E.STATE.unlink()
        for name in ("credentials.json", "foundation-plan.pdf"):
            (V.SCRATCH / name).unlink(missing_ok=True)
        result["finished"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        (out / "run.json").write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str))
    print(json.dumps({k: result.get(k) for k in ("stage", "flow_exit", "error", "import_tasks", "cleanup")}, ensure_ascii=False))
    raise SystemExit(int(bool(result.get("error") or result.get("flow_exit"))))


if __name__ == "__main__":
    main()
