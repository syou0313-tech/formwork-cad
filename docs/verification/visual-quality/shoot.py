#!/usr/bin/env python3
"""3D・2D の見た目の改善（計画 ~/.claude/plans/formwork-visual-quality-2026-11-24.md）の、前後の写真を同じ構図で撮る道具。

  flock -w 1800 -E 75 ~/.claude/autorun/heavy.lock python3 -I shoot.py <段の名前> <commit> [--image <画面のイメージ>] [--case yh|gifu] [--hold]

1. 隔離環境（completion-condition-1 の道具・網は内部・AI のキーは空・入れ物の名前は fwvq-）に、案件の DB の写しを戻す
     yh   = イエローハットの実画面の流れの後の写し（第 106 回）と図面
     gifu = 4 階建ての構造図一式の読み直しの計算後の写し（答えの棚の structural-set-reread-no-answers）と図面
2. 合成の利用者を 1 人足し、画面のコンテナを 127.0.0.1:3848 に出す（--image が無ければ commit の frontend から作る）
3. Windows の Chrome を Windows 側の node（shoot.mjs）から動かし、1920×1080・拡大率 100% で撮る（翔さんと同じ書体・同じ画面）
4. 片付け（この道具が作った fwvq- の入れ物と網だけ）

写真と測った値は案件の名前・図面が写るので、リポジトリの外（~/reports/autorun/formwork-cad/visual/<段の名前>/）に置く。
公開中の formwork-*-dev には触れない。--hold は撮らずに起こしたまま待つ（scratch/stop を置くと片付ける。構図を決める時だけ使う）。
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

BACKUPS = Path.home() / "backups/formwork-cad"
OUT = BACKUPS / "visual-quality"
SCRATCH = OUT / "scratch"
PHOTOS = Path.home() / "reports/autorun/formwork-cad/visual"
WIN_NODE = "/mnt/c/Program Files/nodejs/node.exe"
E.PREFIX = "fwvq-"
E.NET = E.PREFIX + "net"
E.N = {k: E.PREFIX + k for k in ("db", "redis", "api", "worker")}
E.SCRATCH = SCRATCH
E.STATE = SCRATCH / "state.json"
E.RESULT = SCRATCH / "engine-result.json"
E.PRIVATE = OUT / "engine"
W.OUT, W.SCRATCH = OUT, SCRATCH
W.UI_NAME, W.UI_NET, W.UI_PORT = "fwvq-ui", "fwvq-ui-net", 3848
CASES = {
    "yh": {"pid": "f9de3e00-1f0a-41d6-b00b-ecc0daed4bbd",
           "dump": BACKUPS / "yellowhat-screen2/yellowhat-screen2-after-flow-20261124.sql.gz",
           "drawing": (BACKUPS / "answer-shelf/drawings/yellowhat/基礎伏図.pdf",
                       "ef0e229a-9afc-4c6f-9335-249bef10a18d.pdf")},
    "gifu": {"pid": W.PID,
             "dump": BACKUPS / "answer-shelf/snapshots/structural-set-reread-no-answers/after-calc-20261123T080226Z-e6a740d.sql.gz",
             "drawing": (BACKUPS / "question-list-ui/scratch/uploads/drawings" / W.PID / "5c8e79a9-a67d-4ec7-8506-ab5f2898f1ee.pdf",
                         "5c8e79a9-a67d-4ec7-8506-ab5f2898f1ee.pdf")},
}


def win(path):
    return subprocess.run(["wslpath", "-w", str(path)], capture_output=True, text=True, check=True).stdout.strip()


def one(case_id, commit, tag, stage, hold):
    case = CASES[case_id]
    out = PHOTOS / stage
    out.mkdir(parents=True, exist_ok=True)
    result = {"case": case_id, "commit": commit, "frontend_image": tag, "started": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    E.DUMP = case["dump"]
    E.P = {case_id: case["pid"]}
    uploads = SCRATCH / "uploads"
    if uploads.exists():
        shutil.rmtree(uploads)
    folder = uploads / "drawings" / case["pid"]
    folder.mkdir(mode=0o700, parents=True)
    shutil.copyfile(case["drawing"][0], folder / case["drawing"][1])
    E.UPLOADS = uploads
    try:
        W.log(f"{case_id}: stack up")
        with open(W.LOGS / f"vq-{case_id}-up.log", "w") as handle, contextlib.redirect_stdout(handle):
            E.up(commit)
        api_ip = E.load_state()["api_url"].split("//")[1].split(":")[0]
        password, email = secrets.token_urlsafe(18), f"ui-check-{secrets.token_hex(4)}@example.invalid"
        code = (W.USER_CODE.replace("PID_", json.dumps(case["pid"])).replace("EMAIL_", json.dumps(email))
                .replace("PASSWORD_", json.dumps(password)))
        E.sh(["docker", "exec", "-i", E.N["api"], "python", "-B", "-"], stdin=code)
        W.private(SCRATCH / "credentials.json", {"email": email, "password": password})
        assert W.ui_up(tag, api_ip), "画面のコンテナが起きない"
        job = {"case": case_id, "pid": case["pid"], "origin": f"http://localhost:{W.UI_PORT}", "stage": stage,
               "credentials": win(SCRATCH / "credentials.json"), "out": win(out),
               "views": win(HERE / "views.json"), "playwright": win(ROOT / "frontend/node_modules/playwright-core")}
        W.private(SCRATCH / "job.json", job)
        if hold:
            W.log("hold")
            while not (SCRATCH / "stop").exists():
                time.sleep(2)
            (SCRATCH / "stop").unlink()
        else:
            W.log(f"{case_id}: shoot")
            with open(W.LOGS / f"vq-{case_id}-shoot.log", "w") as handle:
                result["shoot_exit"] = subprocess.run(
                    ["timeout", "1500", WIN_NODE, win(HERE / "shoot.mjs"), win(SCRATCH / "job.json")],
                    stdout=handle, stderr=subprocess.STDOUT).returncode
    except Exception as exc:  # 片付けは必ず行う
        result["error"] = f"{type(exc).__name__}: {exc}"[:600]
        W.log(result["error"])
    finally:
        W.sh(["docker", "rm", "-f", W.UI_NAME])
        W.sh(["docker", "network", "rm", W.UI_NET])
        with open(W.LOGS / f"vq-{case_id}-down.log", "w") as handle, contextlib.redirect_stdout(handle):
            E.down()
        if E.STATE.exists():
            result["cleanup"] = E.load_state().get("down")
            E.STATE.unlink()
        (SCRATCH / "credentials.json").unlink(missing_ok=True)
        result["finished"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        (out / f"run-{case_id}.json").write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str))
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("stage")
    parser.add_argument("commit")
    parser.add_argument("--image")
    parser.add_argument("--case", choices=sorted(CASES), action="append")
    parser.add_argument("--hold", action="store_true")
    args = parser.parse_args()
    commit = E.sh(["git", "-C", str(ROOT), "rev-parse", args.commit])
    SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)
    tag = args.image or W.build_image(commit)[0]
    failed = 0
    for case_id in args.case or ["yh", "gifu"]:
        result = one(case_id, commit, tag, args.stage, args.hold)
        print(json.dumps({k: result.get(k) for k in ("case", "shoot_exit", "error", "cleanup")}, ensure_ascii=False))
        failed |= int(bool(result.get("error") or result.get("shoot_exit")))
    raise SystemExit(failed)


if __name__ == "__main__":
    main()
