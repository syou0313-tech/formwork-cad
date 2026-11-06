#!/usr/bin/env python3
"""別の部材への並列 PATCH で、利用者に見える 409 が出ないことを測る（隔離環境専用）。

B-1 の反証の「4 並列・別の部材へ 348 PUT で 200 が 117、409 が 231」と同じ条件を測る。
製品コードを import しない。部材ごとの保存値も最後に読み直して、要求した値と部材別に照合する。

使い方:
    python3 -I patch_parallel.py [--mode patch|put] [--workers 4] [--requests 348] [--org g] [--output 結果.txt]

終了値: 0=全件 200 かつ保存値が一致 / 1=それ以外 / 2=エラー
"""
import argparse
import datetime
import http.cookiejar
import json
import re
import statistics
import sys
import threading
import time
import urllib.error
import urllib.request

ALLOWED_API = re.compile(r"^http://127\.0\.0\.1:8821$")
PASSWORD = "Audit-Local-2026!"  # 隔離環境専用の合成パスワード
XFF = "198.51.100.68"
PUT_FIELDS = ("type", "name", "width", "height", "depth", "pos_x", "pos_y", "pos_z")


class Api:
    def __init__(self, base):
        if not ALLOWED_API.match(base):
            raise SystemExit(f"隔離環境以外には送りません: {base}")
        self.base = base
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def request(self, method, path, body=None, timeout=120):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json", "X-Forwarded-For": XFF})
        try:
            with self.opener.open(req, timeout=timeout) as res:
                raw, code = res.read(), res.status
        except urllib.error.HTTPError as err:
            raw, code = err.read(), err.code
        return code, json.loads(raw) if raw else None

    def must(self, method, path, body=None):
        code, payload = self.request(method, path, body)
        if code not in (200, 201):
            raise RuntimeError(f"{method} {path} -> {code}: {str(payload)[:300]}")
        return payload


def login(base, org):
    api = Api(base)
    api.must("POST", "/api/auth/login", {"email": f"owner-{org}@audit-{org}.example.com", "password": PASSWORD})
    return api


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("patch", "put"), default="patch")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--requests", type=int, default=348)
    parser.add_argument("--api", default="http://127.0.0.1:8821")
    parser.add_argument("--org", default="g")
    parser.add_argument("--output")
    args = parser.parse_args()

    lines = []

    def report(text):
        print(text, flush=True)
        lines.append(text)

    exit_code = 2
    try:
        api = login(args.api, args.org)
        stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        project = api.must("POST", "/api/projects", {"name": f"並列保存-{args.mode}-{stamp}"})
        floor_id = project["floors"][0]["id"]
        count = args.requests // args.workers
        bodies = [{"type": "GIR", "name": f"G{i:03d}", "width": 5.0, "depth": 0.3, "height": 0.7,
                   "pos_x": float(i % 40) * 10, "pos_y": float(i // 40) * 10, "pos_z": 2.65}
                  for i in range(args.workers)]
        created = api.must("POST", f"/api/floors/{floor_id}/members/bulk", bodies)
        report(f"条件: {args.mode} {args.workers} 並列、部材は担当ごとに別（{len(created)} 部材）、各 {count} 回、合計 {count * args.workers} 回。案件 {project['id']}")

        statuses, durations, bodies_409 = [], [], []
        lock = threading.Lock()
        finals = {}

        # ログインは回数制限と同時実行の 409 があるので、測定の対象にせず 1 回だけにする

        def worker(member):
            session = api
            current = member
            for step in range(count):
                value = round(5.0 + (step + 1) * 0.01, 3)
                if args.mode == "patch":
                    body = {"changes": {"width": value}, "expected": {"width": current["width"]}}
                    method = "PATCH"
                else:
                    body = {field: current[field] for field in PUT_FIELDS}
                    body["width"] = value
                    method = "PUT"
                started = time.monotonic()
                code, payload = session.request(method, f"/api/members/{member['id']}", body)
                elapsed = time.monotonic() - started
                with lock:
                    statuses.append(code)
                    durations.append(elapsed)
                    if code == 409:
                        bodies_409.append((payload or {}).get("error", {}).get("code"))
                if code == 200:
                    current = payload
                    with lock:
                        finals[member["id"]] = value

        started_all = time.monotonic()
        threads = [threading.Thread(target=worker, args=(m,)) for m in created]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        wall = time.monotonic() - started_all

        counted = {code: statuses.count(code) for code in sorted(set(statuses))}
        report(f"結果: {counted} 所要 {wall:.1f} 秒。応答時間 中央値 {statistics.median(durations) * 1000:.0f}ms 最大 {max(durations) * 1000:.0f}ms")
        if bodies_409:
            report(f"409 の code: { {c: bodies_409.count(c) for c in set(bodies_409)} }")

        mismatched = []
        for member in created:
            saved = api.must("GET", f"/api/members/{member['id']}")["width"]
            if finals.get(member["id"]) != saved:
                mismatched.append((member["id"], finals.get(member["id"]), saved))
        report(f"部材別の保存値と最後に成功した要求の値: 一致 {len(created) - len(mismatched)} 不一致 {mismatched}")
        exit_code = 0 if set(statuses) == {200} and not mismatched else 1
    except Exception as error:
        report(f"エラー {type(error).__name__}: {error}")

    if args.output:
        with open(args.output, "a", encoding="utf-8") as out:
            out.write("\n".join(lines) + f"\n終了値 {exit_code}\n\n")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
