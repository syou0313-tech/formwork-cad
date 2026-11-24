#!/usr/bin/env python3
"""実際の AI での初回の通し（作業指示書 W1-e）。隔離環境と、1 段ずつ動かす Windows の Chrome を用意する。

  python3 live_run.py up <commit> --image <画面のイメージ> --pdf <図面> --out <非公開の置き場>
  python3 live_run.py driver --out <置き場>            # 裏で動かしたままにする（Windows の node と Chrome）
  python3 live_run.py step --out <置き場> <段の .mjs>   # driver に 1 段を渡し、結果を待って表示する
  python3 live_run.py usage --out <置き場>             # AI の要求・トークン・費用の計算値
  python3 live_run.py down --out <置き場>

run_first_run.py（合成の図面・代役の AI・自動試験）と違い、図面の頁が外部の AI へ送られ、費用が出る。送ってよい図面だけを使う。
環境は ../2026-11-11-real-reading/live_stack.py（空の DB・処理担当だけ外へ出る）。画面は 127.0.0.1:3850 だけに出す。
段の道具・写真・帳票は値を含むので <置き場>（リポジトリの外・権限 700）にだけ置く。
"""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
RR = HERE.parent / "2026-11-11-real-reading"
UI_NAME, UI_PORT = "fwlive-ui", 3850
WIN_NODE = "/mnt/c/Program Files/nodejs/node.exe"


def sh(args, **kw):
    return subprocess.run(args, capture_output=True, text=True, **kw)


def win(path):
    return sh(["wslpath", "-w", str(path)], check=True).stdout.strip()


def stack_env(out):
    folder = out / "stack"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    return {**os.environ, "FWQO_STATE_DIR": str(folder), "FWRR_PRIVATE_DIR": str(out / "private")}


def stack(out, *args):
    return sh([sys.executable, str(RR / "live_stack.py"), *args], env=stack_env(out))


def names(out):
    state = json.loads(next((out / "stack").glob("*state*.json")).read_text())
    return state["names"], state["networks"]


def up(args):
    out = args.out
    for folder in (out, out / "shots", out / "steps"):
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    made = stack(out, "up", args.commit, "--record", str(out / "stack-record.json"))
    (out / "up.out").write_text(made.stdout + made.stderr)
    if made.returncode:
        raise SystemExit(f"隔離環境が起きない（{out / 'up.out'}）")
    containers, networks = names(out)
    details = json.loads(sh(["docker", "inspect", containers["api"]]).stdout)[0]
    api_ip = details["NetworkSettings"]["Networks"][networks["published"]]["IPAddress"]
    sh(["docker", "run", "-d", "--pull", "never", "--name", UI_NAME, "--network", networks["published"], "--add-host",
        f"backend:{api_ip}", "-p", f"127.0.0.1:{UI_PORT}:3000", args.image], check=True)
    for _ in range(90):
        if sh(["curl", "-s", "-o", "/dev/null", "-w", "%{http_code}", f"http://127.0.0.1:{UI_PORT}/api/health"]).stdout == "200":
            break
        time.sleep(1)
    else:
        raise SystemExit("画面が起きない")
    pdf = out / "drawing.pdf"
    pdf.write_bytes(args.pdf.read_bytes())
    job = {"origin": f"http://localhost:{UI_PORT}", "credentials": win(out / "stack" / "credentials.json"), "pdf": win(pdf),
           "out": win(out), "playwright": win(HERE.parents[2] / "frontend/node_modules/playwright-core")}
    (out / "job.json").write_text(json.dumps(job))
    print("ok", UI_PORT)


def driver(args):
    (args.out / "stop").unlink(missing_ok=True)
    raise SystemExit(subprocess.run([WIN_NODE, win(HERE / "live_driver.mjs"), win(args.out / "job.json")]).returncode)


def step(args):
    number = len(list((args.out / "steps").glob("*.mjs"))) + 1
    name = f"{number:02d}-{args.file.stem}"
    (args.out / "steps" / f"{name}.mjs").write_text(args.file.read_text())
    result = args.out / "steps" / f"{name}.json"
    for _ in range(args.wait):
        if result.exists():
            break
        time.sleep(1)
    print(result.read_text()[:args.chars] if result.exists() else "まだ終わらない")


def usage(args):
    containers, _ = names(args.out)
    spec = importlib.util.spec_from_file_location("read_trial", RR / "read_trial.py")
    os.environ.update(stack_env(args.out))
    trial = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(trial)
    trial.usage(args)
    tag = secrets.token_hex(2)
    logs = sh(["docker", "logs", containers["worker"]])
    (args.out / f"worker-{tag}.log").write_text(logs.stdout + logs.stderr)


def down(args):
    (args.out / "stop").write_text("")
    sh(["docker", "rm", "-f", UI_NAME])
    result = stack(args.out, "down", "--record", str(args.out / "stack-record.json"))
    (args.out / "job.json").unlink(missing_ok=True)
    print(result.stdout[-1500:], result.stderr[-500:])
    raise SystemExit(result.returncode)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("up", "driver", "step", "usage", "down"):
        p = sub.add_parser(name)
        p.add_argument("--out", type=Path, required=True)
        if name == "up":
            p.add_argument("commit")
            p.add_argument("--image", required=True)
            p.add_argument("--pdf", type=Path, required=True)
        if name == "step":
            p.add_argument("file", type=Path)
            p.add_argument("--wait", type=int, default=100)
            p.add_argument("--chars", type=int, default=4000)
    args = parser.parse_args()
    {"up": up, "driver": driver, "step": step, "usage": usage, "down": down}[args.command](args)


if __name__ == "__main__":
    main()
