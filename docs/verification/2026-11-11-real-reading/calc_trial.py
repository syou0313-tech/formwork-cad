#!/usr/bin/env python3
"""隔離環境の案件で積算を実行し、所要時間と、階・種類ごとの数量を保存する（2026-11-11）。

read_trial.py と同じ隔離環境・同じ資格情報を使う（公開中の環境には送らない）。AI は使わない。

  export FWQO_STATE_DIR=<live_stack の状態> FWRR_PRIVATE_DIR=<非公開の場所>
  python3 calc_trial.py            # 積算（厳密）を実行して、終わるまで待つ
"""
import collections
import datetime
import json
import time

import read_trial


def main():
    api = read_trial.Api()
    state = read_trial.load_state()
    pid = state["project_id"]
    started = time.time()
    accepted = api.must("POST", f"/api/projects/{pid}/calculation/recalc")
    task_id = accepted.get("task_id") or accepted.get("id")
    task, elapsed = read_trial.wait_task(api, task_id, "積算")
    floors = {}
    for name, fid in state["floors"].items():
        payload = api.must("GET", f"/api/floors/{fid}/members")
        members = payload.get("members") or []
        if not members:
            continue
        by_type = collections.defaultdict(lambda: {"count": 0, "with_area": 0, "formwork_area": 0.0, "concrete_volume": 0.0})
        for member in members:
            row = by_type[member.get("type")]
            row["count"] += 1
            if member.get("formwork_area") is not None:
                row["with_area"] += 1
                row["formwork_area"] += float(member["formwork_area"])
            row["concrete_volume"] += float(member.get("concrete_volume") or 0.0)
        floors[name] = {kind: {key: round(value, 2) if isinstance(value, float) else value for key, value in row.items()}
                        for kind, row in sorted(by_type.items())}
    record = {"project_id": pid, "elapsed_seconds": round(elapsed, 1), "wall_seconds": round(time.time() - started, 1),
              "task_status": task.get("status"), "task_result": task.get("result"), "floors": floors}
    path = read_trial.private_write(f"calc-{datetime.datetime.now().strftime('%H%M%S')}.json", record)
    result = task.get("result") or {}
    print(json.dumps({"status": task.get("status"), "elapsed_seconds": round(elapsed, 1),
                      "message": str(result.get("message"))[:160], "floors": floors, "saved_to": str(path)},
                     ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
