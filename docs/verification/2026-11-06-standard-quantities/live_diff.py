#!/usr/bin/env python3
"""稼働の複製を隔離環境で再計算して、結果を部材別に保存する。稼働には送らない（127.0.0.1:8823 だけ）。
使い方: live_diff.py <トークンの file> <出力 JSON>"""
import json, sys, time, urllib.request, urllib.error
BASE = "http://127.0.0.1:8823"
token = open(sys.argv[1]).read().strip()
def call(method, path, body=None, timeout=300):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json", "Cookie": f"access_token={token}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return res.status, json.loads(res.read() or b"null")
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, raw[:300].decode("utf-8", "replace")
code, projects = call("GET", "/api/projects")
assert code == 200, projects
projects = projects if isinstance(projects, list) else projects.get("items", projects.get("projects"))
out = {}
for p in projects:
    pid = p["id"]
    t0 = time.time()
    code, r = call("POST", f"/api/projects/{pid}/calculation/recalc", timeout=600)
    status = None
    if code == 202:
        tid = r["task_id"]
        while True:
            time.sleep(3)
            c, t = call("GET", f"/api/spatial-calc/tasks/{tid}")
            status = t.get("status") if isinstance(t, dict) else None
            if status in ("COMPLETED", "FAILED") or time.time() - t0 > 1800:
                break
    c, detail = call("GET", f"/api/projects/{pid}", timeout=300)
    members = []
    for f in (detail.get("floors") or []) if isinstance(detail, dict) else []:
        for m in f.get("members") or []:
            members.append({k: m.get(k) for k in ("id", "type", "width", "depth", "height", "formwork_area", "formwork_area_sfcgal",
                                                  "concrete_volume", "is_locked", "is_deleted", "needs_review", "calculation_status")}
                           | {"floor": f.get("id"), "missing": (m.get("input_status") or {}).get("missing_fields")})
    c3, report = call("GET", f"/api/projects/{pid}/calculation", timeout=300)
    adopted = {}
    if isinstance(report, dict):
        for row in report.get("details") or []:
            adopted[row.get("member_id") or row.get("id")] = {k: row.get(k) for k in ("name", "type", "formwork_area", "area_source", "concrete_volume", "calculation_status", "calculation_errors")}
    out[pid] = {"recalc_http": code, "task": status, "seconds": round(time.time() - t0), "members": members, "adopted": adopted,
                "report_keys": sorted(report.keys()) if isinstance(report, dict) else None,
                "totals": {k: report.get(k) for k in ("total_formwork_area", "total_concrete_volume", "completion") if isinstance(report, dict)},
                "completion": detail.get("calculation_completion") if isinstance(detail, dict) else None,
                "error": None if code == 202 else str(r)[:200]}
    print(pid[-7:], "http", code, status, "部材", len(members), f"{out[pid]['seconds']} 秒", flush=True)
    json.dump(out, open(sys.argv[2], "w"), ensure_ascii=False)
print("done")
