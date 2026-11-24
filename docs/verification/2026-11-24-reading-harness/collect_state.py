#!/usr/bin/env python3
"""取り込んだままの案件の状態（準備・質問・見張り・値の出どころ）を、隔離環境の API から読んで非公開の場所へ残す（読むだけ）。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "2026-11-11-real-reading"))
from read_trial import Api  # noqa: E402

out = Path(sys.argv[1])
pid = json.loads((out / "trial-state.json").read_text())["project_id"]
api = Api()
for name, path in (("readiness", f"/api/projects/{pid}/readiness"), ("questions", f"/api/projects/{pid}/questions"),
                   ("watch", f"/api/projects/{pid}/watch"), ("value-sources", f"/api/projects/{pid}/value-sources?all_members=true"),
                   ("project", f"/api/projects/{pid}")):
    code, payload = api.request("GET", path)
    (out / f"{name}.json").write_text(json.dumps({"code": code, "payload": payload}, ensure_ascii=False))
    print(name, code)
