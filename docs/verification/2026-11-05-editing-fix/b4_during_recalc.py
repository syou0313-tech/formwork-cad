#!/usr/bin/env python3
"""積算の走行中と裏の形状更新の直後に PATCH を続けて、拒否の件数と要再計算の印を確かめる（隔離環境専用）。

計算中の編集は要再計算の印が残ること（古い数量が計算済みに見えないこと）も確かめる。
使い方: python3 -I b4_during_recalc.py <案件 ID> [--output 結果.txt]
"""
import argparse
import http.cookiejar
import json
import statistics
import subprocess
import sys
import time
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8821"
XFF = "198.51.100.68"
PASSWORD = "Audit-Local-2026!"  # 隔離環境専用の合成パスワード


class Api:
    def __init__(self):
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def request(self, method, path, body=None, timeout=180):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(BASE + path, data=data, method=method,
                                     headers={"Content-Type": "application/json", "X-Forwarded-For": XFF})
        started = time.monotonic()
        try:
            with self.opener.open(req, timeout=timeout) as res:
                raw, code = res.read(), res.status
        except urllib.error.HTTPError as err:
            raw, code = err.read(), err.code
        return code, json.loads(raw) if raw else None, time.monotonic() - started


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("project_id")
    parser.add_argument("--output")
    args = parser.parse_args()
    api = Api()
    assert api.request("POST", "/api/auth/login",
                       {"email": "owner-g@audit-g.example.com", "password": PASSWORD})[0] == 200
    _, project, _ = api.request("GET", f"/api/projects/{args.project_id}")
    members = [m for f in project["floors"] for m in f["members"] if m["type"] in ("GIR", "COL")][:60]
    code, accepted, _ = api.request("POST", f"/api/projects/{args.project_id}/calculation/recalc")
    if code != 202:
        raise SystemExit(f"積算を始められません {code}: {accepted}")
    started = time.monotonic()
    task_id = accepted["task_id"]
    codes, codes_409, durations = [], [], []
    state = "PENDING"
    step = 0
    last_poll = 0.0
    while state not in ("COMPLETED", "FAILED") and time.monotonic() - started < 900:
        member = members[step % len(members)]
        step += 1
        _, seen, _ = api.request("GET", f"/api/members/{member['id']}")
        code, body, took = api.request("PATCH", f"/api/members/{member['id']}", {
            "changes": {"height": round(seen["height"] + 0.001, 4)}, "expected": {"height": seen["height"]}})
        codes.append(code)
        durations.append(took)
        if code == 409:
            codes_409.append(((body or {}).get("error") or {}).get("code"))
        time.sleep(0.5)
        if time.monotonic() - last_poll > 3:
            last_poll = time.monotonic()
            state = api.request("GET", f"/api/spatial-calc/tasks/{task_id}")[1]["status"]
    stale = subprocess.run(
        ["docker", "exec", "fwfix-db", "psql", "-U", "postgres", "-d", "formwork_dev", "-tAc",
         f"SELECT calculation_stale_at IS NOT NULL FROM projects WHERE id='{args.project_id}'"],
        capture_output=True, text=True).stdout.strip()
    lines = [
        f"積算の走行中の PATCH（案件 {args.project_id}、{len(members)} 部材を順に、高さを 1mm ずつ）: 積算 {state} {time.monotonic() - started:.0f} 秒",
        f"状態 { {c: codes.count(c) for c in sorted(set(codes))} }、409 の code { {c: codes_409.count(c) for c in set(codes_409)} }、"
        f"応答時間 中央値 {statistics.median(durations) * 1000:.0f}ms 最大 {max(durations) * 1000:.0f}ms",
        f"終了後の要再計算の印（計算中に編集したので t が正しい）: {stale}",
    ]
    print("\n".join(lines))
    if args.output:
        with open(args.output, "a", encoding="utf-8") as stream:
            stream.write("\n".join(lines) + "\n\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
