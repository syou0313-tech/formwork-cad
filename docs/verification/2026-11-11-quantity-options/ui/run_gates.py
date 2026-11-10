#!/usr/bin/env python3
"""画面の検証の入口を frontend/ で CI（.github/workflows/ci.yml）と同じ順に流し、終了値と件数を残す。

    python3 -I -B run_gates.py <gates.json> <ログの置き場（リポジトリの外）> [--frontend <dir> --commit <sha>]
        [--only <段の名前> --note <やり直しの理由>]   # 1 つの段だけやり直し、gates.json に 2 回目として足す

順: 型検査（npx next typegen && npx tsc --noEmit）→ 静的検査（npm run lint）→ 試験（npm test -- --run）→
ビルド（npm run build）。CI の npm audit は registry への通信が要るので、ここでは流さない。
--frontend を付けると、git archive で取り出した frontend/（画面イメージを作った元ソース）で流す。
worktree の frontend/ で流すと tsc が追跡対象の tsconfig.tsbuildinfo を書き換え、並行の作業と混ざるため。
その時は取り出した各ファイルが --commit の中身と同じことを先に確かめる（違えば流さない）。
失敗しても次の段は流す（どの段で何件かを全部残すため）。ログは長いので要約だけを JSON に書く。
"""
import datetime
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
FRONT = HERE.parents[3] / "frontend"
NODE_BIN = "/home/syou/.nvm/versions/node/v22.23.4/bin"
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
STEPS = [
    ("型検査", "npx next typegen && npx tsc --noEmit"),
    ("静的検査", "npm run lint"),
    ("試験（全件）", "npm test -- --run"),
    ("ビルド", "npm run build"),
]


def summarize(name, text):
    lines = [ANSI.sub("", line).rstrip() for line in text.splitlines()]
    if name == "型検査":
        return {"type_errors": sum(1 for line in lines if re.search(r"error TS\d+", line)),
                "tail": [line for line in lines[-5:] if line.strip()]}
    if name == "静的検査":
        return {"errors": sum(1 for line in lines if re.match(r"^\d+:\d+\s+Error:", line.strip())),
                "warnings": sum(1 for line in lines if re.match(r"^\d+:\d+\s+Warning:", line.strip())),
                "tail": [line for line in lines[-3:] if line.strip()]}
    if name == "試験（全件）":
        keep = [line.strip() for line in lines
                if re.match(r"^\s*(Test Files|Tests|Errors|Duration|Start at)\b", line)]
        unhandled = [line.strip() for line in lines if "Unhandled" in line or "unhandled" in line][:10]
        return {"summary": keep, "unhandled_mentions": unhandled}
    if name == "ビルド":
        keep = [line.strip() for line in lines
                if any(mark in line for mark in ("Compiled", "Generating static pages", "/projects/[id]", "First Load JS shared"))]
        return {"summary": keep[-8:]}
    return {}


# 検証の段そのものが書き換える、追跡されている生成物（tsc の差分の記録・Next の型の宣言）。やり直しの時の照合から外し、
# 違っていたことだけ記録する（ソースの一致の判定には使わない）
GENERATED = {"frontend/tsconfig.tsbuildinfo", "frontend/next-env.d.ts"}


def verify_export(front, commit):
    """取り出した frontend/ の各ファイル（node_modules・.next など作られる物を除く）が commit の中身と同じか"""
    repo = HERE.parents[3]
    listing = subprocess.run(["git", "-C", str(repo), "ls-tree", "-r", commit, "frontend"],
                             capture_output=True, text=True, check=True).stdout.splitlines()
    mismatches, generated_changed = [], []
    for line in listing:
        meta, path = line.split("\t", 1)
        blob = meta.split()[2]
        local = front.parent / path
        actual = subprocess.run(["git", "hash-object", str(local)], capture_output=True, text=True).stdout.strip() \
            if local.exists() else None
        if actual != blob:
            (generated_changed if path in GENERATED else mismatches).append(path)
    return {"commit": subprocess.run(["git", "-C", str(repo), "rev-parse", commit], capture_output=True, text=True).stdout.strip(),
            "frontend_tree": subprocess.run(["git", "-C", str(repo), "rev-parse", f"{commit}:frontend"],
                                            capture_output=True, text=True).stdout.strip(),
            "files": len(listing), "mismatches": mismatches, "generated_changed_by_earlier_steps": generated_changed}


def main():
    out, log_dir = Path(sys.argv[1]), Path(sys.argv[2])
    extra = sys.argv[3:]
    front = Path(extra[extra.index("--frontend") + 1]).resolve() if "--frontend" in extra else FRONT
    commit = extra[extra.index("--commit") + 1] if "--commit" in extra else None
    log_dir.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, PATH=f"{NODE_BIN}:{os.environ.get('PATH', '')}", NO_COLOR="1", FORCE_COLOR="0")
    node = subprocess.run(["node", "-v"], capture_output=True, text=True, env=env).stdout.strip()
    git = lambda *args: subprocess.run(["git", "-C", str(FRONT), *args], capture_output=True, text=True).stdout.strip()
    record = {"started_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(), "node": node,
              "worktree_head": git("rev-parse", "HEAD"),
              "worktree_frontend_uncommitted": [line for line in git("status", "--porcelain", "--", ".").splitlines() if line],
              "frontend_dir": "worktree" if front == FRONT else "clean-export", "steps": []}
    if front != FRONT:
        if not commit:
            raise SystemExit("--frontend には --commit が要ります")
        record["export_check"] = verify_export(front, commit)
        if record["export_check"]["mismatches"]:
            message = f"取り出した frontend/ が {commit} と違います: {record['export_check']['mismatches'][:5]}"
            if "--only" not in extra:  # やり直しの時は前の記録を上書きしない
                out.write_text(json.dumps(record, ensure_ascii=False, indent=1) + "\n")
            raise SystemExit(message)
    only = extra[extra.index("--only") + 1] if "--only" in extra else None
    if only:
        # やり直し: 前の記録を残したまま、その段の 2 回目以降として足す
        previous = json.loads(out.read_text())
        previous.setdefault("retries", []).append({"started_at_utc": record["started_at_utc"],
                                                   "note": extra[extra.index("--note") + 1] if "--note" in extra else None,
                                                   "export_check": record.get("export_check")})
        record = previous
    for name, command in STEPS:
        if only and name != only:
            continue
        started = time.monotonic()
        result = subprocess.run(["bash", "-c", command], cwd=front, env=env, capture_output=True, text=True, timeout=3600)
        text = result.stdout + "\n" + result.stderr
        log = log_dir / f"gate-{len(record['steps']) + 1}.log"
        log.write_text(text)
        attempt = 1 + sum(1 for step in record["steps"] if step["name"] == name)
        record["steps"].append({"name": name, "attempt": attempt, "command": command, "exit_code": result.returncode,
                                "seconds": round(time.monotonic() - started, 1), "log": str(log),
                                **summarize(name, text)})
        print(json.dumps({"step": name, "attempt": attempt, "exit_code": result.returncode,
                          "seconds": record["steps"][-1]["seconds"]}, ensure_ascii=False), flush=True)
    record["finished_at_utc"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    latest = {}
    for step in record["steps"]:
        latest[step["name"]] = step  # 段ごとに最後の回で判定する（前の回の記録は残す）
    record["all_zero"] = all(step["exit_code"] == 0 for step in latest.values())
    out.write_text(json.dumps(record, ensure_ascii=False, indent=1) + "\n")
    return 0 if record["all_zero"] else 1


if __name__ == "__main__":
    sys.exit(main())
