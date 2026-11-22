"""設備基礎の答えの欄（C5・2026-11-22）の実画面の確かめ。

壁の質問の画面の確かめ（`../2026-11-21-wall-questions-ui/run_check.py`）と同じ隔離環境（岐阜の読み直しの写し・AI のキーは空・
網は内部）を `fweq-` の名前で起こし、画面のイメージを指定の commit から作って `check_equipment.cjs` を 1 回流す。
読み直し・再計算はしない。見張りの「設備基礎がありません」に画面から寸法と個数を答えて設備基礎を作り、直した記録から取り消す
（隔離の DB の中だけ・片付けで入れ物ごと消える）。公開中の `formwork-*-dev` には触れない。

使い方: flock -w 1800 -E 75 ~/.claude/autorun/heavy.lock python3 -I run_check.py <commit>
画面写真と結果の全部はリポジトリの外（~/backups/formwork-cad/equipment-answer-ui/）。ここの result.json は件数・合否・秒だけ。
"""
import contextlib
import importlib.util
import json
import secrets
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("wqcheck", HERE.parent / "2026-11-21-wall-questions-ui/run_check.py")
W = importlib.util.module_from_spec(spec)
spec.loader.exec_module(W)
E = W.E

OUT = Path.home() / "backups/formwork-cad/equipment-answer-ui"
SCRATCH = OUT / "scratch"
E.PREFIX = "fweq-"
E.NET = E.PREFIX + "net"
E.N = {k: E.PREFIX + k for k in ("db", "redis", "api", "worker")}
E.SCRATCH = SCRATCH
E.STATE = SCRATCH / "state.json"
E.RESULT = SCRATCH / "engine-result.json"
E.PRIVATE = OUT / "engine"
W.OUT, W.SCRATCH = OUT, SCRATCH
W.UI_NAME, W.UI_NET, W.UI_PORT = "fweq-ui", "fweq-ui-net", 3848
PID = W.PID


def main():
    commit = E.sh(["git", "-C", str(W.ROOT), "rev-parse", sys.argv[1] if len(sys.argv) > 1 else "HEAD"])
    SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)
    result = {"commit": commit, "snapshot": W.SNAPSHOT.name, "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "steps": {}}
    try:
        W.log("image")
        tag, image_id = W.build_image(commit)
        result["frontend_image"] = {"tag": tag, "id": image_id}
        E.UPLOADS = W.SHELF.stage_drawings({"id": W.SHELF_CASE, "drawings": True}, SCRATCH)
        W.log("stack up")
        with open(W.LOGS / "eq-stack-up.log", "w") as handle, contextlib.redirect_stdout(handle):
            E.up(commit)
        state = E.load_state()
        result["steps"]["stack"] = {"restore": state.get("restore"), "alembic": state.get("alembic_after_entrypoint")}
        api_ip = state["api_url"].split("//")[1].split(":")[0]
        password = secrets.token_urlsafe(18)
        email = f"ui-check-{secrets.token_hex(4)}@example.invalid"
        code = (W.USER_CODE.replace("PID_", json.dumps(PID)).replace("EMAIL_", json.dumps(email))
                .replace("PASSWORD_", json.dumps(password)))
        E.sh(["docker", "exec", "-i", E.N["api"], "python", "-B", "-"], stdin=code)
        W.private(SCRATCH / "credentials.json", {"email": email, "password": password})
        W.log("ui up")
        assert W.ui_up(tag, api_ip), "画面のコンテナが起きない"
        W.log("equipment")
        env = {**__import__("os").environ, "FW_FRONT_MODULES": W.MODULES}
        with open(W.LOGS / "eq-ui.log", "w") as handle:
            result["steps"]["ui_exit"] = subprocess.run(
                ["timeout", "2400", "node", str(HERE / "check_equipment.cjs"), f"http://127.0.0.1:{W.UI_PORT}",
                 str(SCRATCH), str(OUT / "ui-equipment.json"), PID], stdout=handle, stderr=subprocess.STDOUT, env=env).returncode
    except Exception as exc:  # 片付けは必ず行う
        result["error"] = f"{type(exc).__name__}: {exc}"[:600]
        W.log(result["error"])
    finally:
        path = OUT / "ui-equipment.json"
        if path.exists():
            data = json.loads(path.read_text())
            result["ui"] = {"checks": data.get("checks"), "page_errors": len(data.get("page_errors", [])),
                            "unexpected_writes": data.get("unexpected_writes"), "measure": data.get("public_measure"),
                            "specs_injected": data.get("specs_injected"), "sent": data.get("sent")}
        try:
            logs = W.sh(["docker", "logs", E.N["api"]])
            (OUT / "api.log").write_text(logs.stdout + logs.stderr)
        except Exception:
            pass
        W.sh(["docker", "rm", "-f", W.UI_NAME])
        W.sh(["docker", "network", "rm", W.UI_NET])
        with open(W.LOGS / "eq-stack-down.log", "w") as handle, contextlib.redirect_stdout(handle):
            E.down()
        result["cleanup"] = E.load_state().get("down") if E.STATE.exists() else None
        if E.STATE.exists():
            E.STATE.rename(SCRATCH / f"state-{time.strftime('%Y%m%dT%H%M%S')}.json")
        result["finished"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        (HERE / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str))
        W.log("done")


if __name__ == "__main__":
    main()
