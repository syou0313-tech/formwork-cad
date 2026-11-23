#!/usr/bin/env python3
"""壁の質問の画面（C4・2026-11-21）の実画面の確かめ。隔離環境だけを相手にする。

  flock -w 1800 -E 75 ~/.claude/autorun/heavy.lock python3 -I run_check.py <commit>

1. 画面のイメージを <commit> の frontend から作る（あれば使う）
2. 答えの棚の岐阜の読み直しの計算後の写し（structural-set-reread-no-answers）を、完成の条件 1 の道具
   （completion-condition-1/run_condition1.py の up/down。網は --internal・AI のキーは空）で隔離の DB に戻し、API と処理担当を起こす
3. 写しの案件の組織に合成の利用者を 1 人足し（隔離の DB だけ・パスワードは毎回ランダム・非公開の場所にだけ置く）、
   画面のコンテナを 127.0.0.1:3846 に出す（API へは画面の中継 /api だけで行く）
4. check_ui.cjs stale（写しのままの状態）: 写しは読みの後に頁の部材（AI の符号未入力の床など）が外されていて、
   壁の帯の鍵（頁の部材の数を含む）が今と違う＝読み直し待ち。見張りの「壁の帯の読み直しが要る図面 N 件」と、
   壁の質問の読み直しの知らせが見える（2026-11-22 第 56 回。前の版は DB の鍵を書き換えて作っていた）
5. 製品の流れ（HTTP → 処理担当・AI なし）で図面の文字を読み直す（答えの棚の read_words。図面は棚の写しを渡す）
6. check_ui.cjs answer: 測り（GET の行の数・推奨の数・状態・秒）と、画面から答える（推奨を受ける・直して答える・外す）
7. HTTP → 処理担当で再計算し、答えから作った壁（印 wall_answer）と壁の答えの記録（wall_answer_asks）を DB で数える
8. check_ui.cjs after: 状態が「答えから壁を作った」・見落としの疑いの壁の項目から壁の質問へ移れる
9. 片付け（この道具が作った fwwq- の入れ物と網だけ）
公開中の formwork-*-dev には触れない（道具の guard と前後の比べ）。顧客の名前・部材の値は非公開の場所（OUT）にだけ書き、
リポジトリの result.json には件数・合否・秒だけを書く。
"""
import importlib.util
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OUT = Path.home() / "backups/formwork-cad/wall-questions-ui"
SCRATCH = OUT / "scratch"
SNAPSHOT = Path.home() / "backups/formwork-cad/answer-shelf/snapshots/structural-set-reread-no-answers/after-calc-20261121T073107Z-d94c148.sql.gz"
PID = "899deb30-8861-4cf3-afe6-50c202e215cf"
UI_PORT = 3846
UI_NAME, UI_NET = "fwwq-ui", "fwwq-ui-net"
MODULES = os.environ.get("FW_FRONT_MODULES") or "/tmp/fw-c4ui/frontend"
LOGS = Path.home() / ".claude/autorun/state/formwork/logs"
PART_ONLY = bool(os.environ.get("FW_WQ_PART"))   # 一部だけの壁の入力の欄の段だけ（再計算をしない）

spec = importlib.util.spec_from_file_location("c1engine", ROOT / "docs/verification/completion-condition-1/run_condition1.py")
E = importlib.util.module_from_spec(spec)
spec.loader.exec_module(E)
E.PREFIX = "fwwq-"
E.NET = E.PREFIX + "net"
E.N = {k: E.PREFIX + k for k in ("db", "redis", "api", "worker")}
E.DUMP = SNAPSHOT
E.SCRATCH = SCRATCH
E.STATE = SCRATCH / "state.json"
E.RESULT = SCRATCH / "engine-result.json"
E.PRIVATE = OUT / "engine"
E.P = {"reread": PID}
E.UPLOADS = None
SHELF_CASE = "structural-set-reread-no-answers"
spec = importlib.util.spec_from_file_location("shelf", ROOT / "docs/verification/answer-shelf/shelf.py")
SHELF = importlib.util.module_from_spec(spec)
spec.loader.exec_module(SHELF)

USER_CODE = r'''
import asyncio, json, sys
from uuid import uuid4, UUID
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from src.config import settings
from src.core.security import get_password_hash
from src.db.models import User, Project
async def main(pid, email, password):
    engine = create_async_engine(settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://"))
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        project = await db.get(Project, UUID(pid))
        db.add(User(id=uuid4(), organization_id=project.organization_id, email=email,
                    hashed_password=get_password_hash(password), role="owner", is_active=True))
        await db.commit()
    await engine.dispose()
    print(json.dumps({"ok": True}))
asyncio.run(main(PID_, EMAIL_, PASSWORD_))
'''

WALL_MEMBERS_SQL = """
select coalesce(json_agg(json_build_object('id', m.id::text, 'type', m.type, 'floor', f.name,
       'formwork_area', m.formwork_area, 'concrete_volume', m.concrete_volume, 'height', m.height,
       'key', m.properties -> 'wall_answer' ->> 'key')), '[]'::json)
from members m join floors f on f.id = m.floor_id
where f.project_id = '{pid}' and not coalesce(m.is_deleted, false) and m.properties ? 'wall_answer'
"""
WALL_TOTAL_SQL = """
select json_build_object('count', count(*), 'area', coalesce(sum(m.formwork_area), 0))
from members m join floors f on f.id = m.floor_id
where f.project_id = '{pid}' and not coalesce(m.is_deleted, false) and m.type = 'WAL'
"""


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def sh(args, **kw):
    return subprocess.run(args, capture_output=True, text=True, **kw)


def private(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1, default=str))
    path.chmod(0o600)


def build_image(commit):
    short = E.sh(["git", "-C", str(ROOT), "rev-parse", "--short", commit])
    tag = f"formwork-cad-frontend:wq-{short}"
    if sh(["docker", "image", "inspect", tag]).returncode != 0:
        src = SCRATCH / f"front-src-{short}"
        subprocess.run(["rm", "-rf", str(src)], check=True)
        src.mkdir(mode=0o700, parents=True)
        archive = subprocess.run(["git", "-C", str(ROOT), "archive", commit, "frontend"], capture_output=True, check=True)
        subprocess.run(["tar", "-x", "-C", str(src)], input=archive.stdout, check=True)
        with open(LOGS / f"wq-image-build-{short}.log", "w") as handle:
            code = subprocess.run(["docker", "build", "--pull=false", "-t", tag, str(src / "frontend")],
                                  stdout=handle, stderr=subprocess.STDOUT).returncode
        subprocess.run(["rm", "-rf", str(src)], check=True)
        assert code == 0, "画面のイメージを作れなかった"
    return tag, E.sh(["docker", "image", "inspect", tag, "--format", "{{.Id}}"])


def ui_up(tag, api_ip):
    sh(["docker", "rm", "-f", UI_NAME])
    if sh(["docker", "network", "inspect", UI_NET]).returncode != 0:
        E.sh(["docker", "network", "create", UI_NET])
    E.sh(["docker", "run", "-d", "--pull", "never", "--name", UI_NAME, "--network", UI_NET,
          "--add-host", f"backend:{api_ip}", "-p", f"127.0.0.1:{UI_PORT}:3000", tag])
    E.sh(["docker", "network", "connect", E.NET, UI_NAME])
    for _ in range(90):
        if sh(["curl", "-s", "-o", "/dev/null", "-w", "%{http_code}", f"http://127.0.0.1:{UI_PORT}/api/health"]).stdout == "200":
            return True
        time.sleep(2)
    return False


def cjs(phase, cred_dir, result_path):
    env = {**os.environ, "FW_FRONT_MODULES": MODULES}
    with open(LOGS / f"wq-ui-{phase}.log", "w") as handle:
        code = subprocess.run(["timeout", "2400", "node", str(HERE / "check_ui.cjs"), phase, f"http://127.0.0.1:{UI_PORT}",
                               str(cred_dir), str(result_path), PID], stdout=handle, stderr=subprocess.STDOUT, env=env).returncode
    return code


def authenticate():
    code = E.TOKEN_CODE.replace("PROJECT_IDS", json.dumps([PID]))
    auth = json.loads(E.sh(["docker", "exec", "-i", E.N["api"], "python", "-B", "-"], stdin=code).splitlines()[-1])
    assert auth["ai_keys_empty"] and not auth["live"], "AI のキーが空でない"
    return auth["orgs"][auth["project_org"][PID]]["token"]


def recalc(url, token):
    status, body = E.call(url, token, "POST", f"/api/projects/{PID}/calculation/recalc")
    assert status == 202, body[:400]
    task_id = json.loads(body)["task_id"]
    started, task = time.monotonic(), {}
    while time.monotonic() - started < 5400:
        code, body = E.call(url, token, "GET", f"/api/spatial-calc/tasks/{task_id}", timeout=30)
        task = json.loads(body) if code == 200 else {"status": f"HTTP {code}"}
        if str(task.get("status", "")).upper().endswith(("COMPLETED", "FAILED", "CANCELLED")):
            break
        time.sleep(5)
    return {"status": str(task.get("status")), "seconds": round(time.monotonic() - started, 1),
            "error": (task.get("error") or "")[:300]}


def main():
    commit = E.sh(["git", "-C", str(ROOT), "rev-parse", sys.argv[1] if len(sys.argv) > 1 else "HEAD"])
    SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)
    result = {"commit": commit, "snapshot": SNAPSHOT.name, "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "steps": {}}
    private_result = {}
    try:
        log("image")
        tag, image_id = build_image(commit)
        result["frontend_image"] = {"tag": tag, "id": image_id}
        E.UPLOADS = SHELF.stage_drawings({"id": SHELF_CASE, "drawings": True}, SCRATCH)
        log("stack up")
        with open(LOGS / "wq-stack-up.log", "w") as handle:
            import contextlib
            with contextlib.redirect_stdout(handle):
                E.up(commit)
        state = E.load_state()
        result["steps"]["stack"] = {"restore": state.get("restore"), "alembic": state.get("alembic_after_entrypoint"),
                                    "api_url_internal": True}
        api_ip = state["api_url"].split("//")[1].split(":")[0]
        password = secrets.token_urlsafe(18)
        email = f"ui-check-{secrets.token_hex(4)}@example.invalid"
        code = (USER_CODE.replace("PID_", json.dumps(PID)).replace("EMAIL_", json.dumps(email))
                .replace("PASSWORD_", json.dumps(password)))
        E.sh(["docker", "exec", "-i", E.N["api"], "python", "-B", "-"], stdin=code)
        private(SCRATCH / "credentials.json", {"email": email, "password": password})
        log("ui up")
        assert ui_up(tag, api_ip), "画面のコンテナが起きない"
        if not PART_ONLY:
            log("stale phase")
            result["steps"]["stale_exit"] = cjs("stale", SCRATCH, OUT / "ui-stale.json")
        token = authenticate()
        log("read words")
        result["steps"]["read_words"] = SHELF.read_words(state["api_url"], token, PID)
        if PART_ONLY:   # 一部だけの壁の入力の欄だけ（2026-11-23 第 84 回・再計算をしない）
            log("part phase")
            result["steps"]["part_exit"] = cjs("part", SCRATCH, OUT / "ui-part.json")
            raise StopIteration("part のみ")
        result["steps"]["walls_before"] = json.loads(E.psql(WALL_TOTAL_SQL.format(pid=PID)))
        if os.environ.get("FW_WQ_HOLD"):   # 調べ物用: 読み直しの後の状態で最大 15 分止めておく（stop の印で片付けへ）
            stop = SCRATCH / "hold-stop"
            stop.unlink(missing_ok=True)
            log("hold")
            for _ in range(180):
                if stop.exists():
                    break
                time.sleep(5)
            raise RuntimeError("hold のみ")
        log("answer phase")
        result["steps"]["answer_exit"] = cjs("answer", SCRATCH, OUT / "ui-answer.json")
        token = authenticate()
        log("recalc")
        result["steps"]["recalc"] = recalc(state["api_url"], token)
        made = json.loads(E.psql(WALL_MEMBERS_SQL.format(pid=PID)) or "[]")
        private_result["wall_answer_members"] = made
        result["steps"]["wall_answer_members"] = {"count": len(made),
                                                  "formwork_area_sum": round(sum(float(m["formwork_area"] or 0) for m in made), 2)}
        result["steps"]["walls_after"] = json.loads(E.psql(WALL_TOTAL_SQL.format(pid=PID)))
        asks = E.psql(f"select coalesce(settings -> 'wall_answer_asks', 'null'::jsonb)::text from projects where id = '{PID}'")
        private_result["wall_answer_asks"] = json.loads(asks)
        log("after phase")
        result["steps"]["after_exit"] = cjs("after", SCRATCH, OUT / "ui-after.json")
    except StopIteration:
        pass
    except Exception as exc:  # 片付けは必ず行う
        result["error"] = f"{type(exc).__name__}: {exc}"[:600]
        log(result["error"])
    finally:
        for phase in (("part",) if PART_ONLY else ("stale", "answer", "after")):
            path = OUT / f"ui-{phase}.json"
            if path.exists():
                data = json.loads(path.read_text())
                result.setdefault("ui", {})[phase] = {"checks": data.get("checks"), "page_errors": len(data.get("page_errors", [])),
                                                      "unexpected_writes": data.get("unexpected_writes"),
                                                      "measure": data.get("public_measure")}
        try:
            logs = sh(["docker", "logs", E.N["api"]])
            (OUT / "api.log").write_text(logs.stdout + logs.stderr)
            logs = sh(["docker", "logs", E.N["worker"]])
            (OUT / "worker.log").write_text(logs.stdout + logs.stderr)
        except Exception:
            pass
        sh(["docker", "rm", "-f", UI_NAME])
        sh(["docker", "network", "rm", UI_NET])
        with open(LOGS / "wq-stack-down.log", "w") as handle:
            import contextlib
            with contextlib.redirect_stdout(handle):
                E.down()
        down = E.load_state().get("down") if E.STATE.exists() else None
        result["cleanup"] = down
        if E.STATE.exists():
            E.STATE.rename(SCRATCH / f"state-{time.strftime('%Y%m%dT%H%M%S')}.json")
        result["finished"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        private(OUT / ("private-result-part.json" if PART_ONLY else "private-result.json"), private_result)
        (HERE / ("result-part.json" if PART_ONLY else "result.json")).write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str))
        log("done")


if __name__ == "__main__":
    main()
