#!/usr/bin/env python3
"""試用データの案件の読み出しにかかる時間を測る（2026-11-11 に手元の一時ファイルで測ったものを道具にした）。

  FWQO_STATE_DIR=<live_stack の状態> FWRR_PRIVATE_DIR=<試用データの置き場> python3 time_reads.py [--repeat 2] [--out <json>]

相手は live_stack.py の隔離環境だけ（read_trial.py の Api を使う。GET だけ）。測るのは、部材ごとに計算根拠を引く
読み出し 4 つ: 積算の読み出し・内訳の行・区分の画面の部材の一覧・積算の前の点検。
結果は時間と応答の大きさだけ（部材ごとの値は出さない）。
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from read_trial import Api, load_state  # noqa: E402

PATHS = ["/calculation", "/export/internal-breakdown/rows", "/face-classes/members", "/readiness"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--out")
    arguments = parser.parse_args()
    api, state = Api(), load_state()
    project = state["project_id"]
    rows = []
    for round_number in range(1, arguments.repeat + 1):
        for path in PATHS:
            started = time.monotonic()
            status, body = api.request("GET", f"/api/projects/{project}{path}", timeout=1800)
            rows.append({"round": round_number, "path": path, "status": status,
                         "seconds": round(time.monotonic() - started, 1), "size": len(str(body))})
            print(json.dumps(rows[-1], ensure_ascii=False), flush=True)
    if arguments.out:
        best = {path: min(row["seconds"] for row in rows if row["path"] == path) for path in PATHS}
        Path(arguments.out).write_text(json.dumps(
            {"measured_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "rows": rows, "best_seconds": best,
             "all_ok": all(row["status"] == 200 for row in rows)}, ensure_ascii=False, indent=1) + "\n")


if __name__ == "__main__":
    main()
