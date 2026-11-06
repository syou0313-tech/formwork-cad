#!/usr/bin/env python3
"""785 部材を 1 回の一括 PATCH で変えた時の所要時間と、接続の時間制限に触れないことを測る（隔離環境専用）。

合成の 1 階に 785 部材（157 部材の組を 5 組、互いに離して置く）。全部材の幅を一括で変え、
要求の所要時間、裏の形状更新の所要時間、DB の最長の文・最長の取引を測り、裏の処理の間に
同じ案件の別の部材へ PATCH を送って拒否されないことを確かめる。

使い方: python3 -I b4_load785.py [--output 結果.txt]
"""
import argparse
import datetime
import http.cookiejar
import json
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8821"
XFF = "198.51.100.68"
PASSWORD = "Audit-Local-2026!"  # 隔離環境専用の合成パスワード
SAMPLE_SQL = (
    "SELECT COALESCE(MAX(EXTRACT(EPOCH FROM now()-query_start)) FILTER (WHERE state='active'),0)::numeric(10,2),"
    " COALESCE(MAX(EXTRACT(EPOCH FROM now()-xact_start)),0)::numeric(10,2),"
    # 名称の保存（測定用の探り）を活動に数えない
    " COUNT(*) FILTER (WHERE state='active' AND query NOT ILIKE 'SELECT members.%'"
    "   AND query NOT ILIKE 'SELECT users.%' AND query NOT ILIKE 'SELECT projects.%'"
    "   AND query NOT ILIKE '%operation_logs%' AND query NOT ILIKE '%UPDATE projects%'"
    "   AND query NOT ILIKE 'UPDATE members SET name%'),"
    " COUNT(*) FILTER (WHERE wait_event_type='Lock')"
    " FROM pg_stat_activity WHERE datname='formwork_dev' AND pid<>pg_backend_pid()"
    " AND backend_type='client backend' AND application_name NOT LIKE 'celery%'"
)


class Api:
    def __init__(self):
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def request(self, method, path, body=None, timeout=300):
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

    def must(self, method, path, body=None, ok=(200, 202)):
        code, payload, _ = self.request(method, path, body)
        if code not in ok:
            raise SystemExit(f"{method} {path} -> {code}: {str(payload)[:300]}")
        return payload


def psql(sql):
    return subprocess.run(["docker", "exec", "fwfix-db", "psql", "-U", "postgres", "-d", "formwork_dev", "-tAc", sql],
                          capture_output=True, text=True, timeout=30).stdout.strip()


def unit(prefix, dx):
    out = []

    def add(t, n, w, d, h, x, y, z):
        out.append({"type": t, "name": f"{prefix}{n}", "width": w, "depth": d, "height": h,
                    "pos_x": x + dx, "pos_y": y, "pos_z": z})
    for i in range(6):
        for j in range(5):
            add("COL", f"C{i}{j}", 0.6, 0.6, 3.0, i * 6.0, j * 6.0, 1.5)
    for j in range(5):
        for i in range(5):
            add("GIR", f"GX{i}{j}", 6.0, 0.3, 0.7, i * 6.0 + 3, j * 6.0, 2.65)
    for i in range(6):
        for j in range(4):
            add("GIR", f"GY{i}{j}", 0.3, 6.0, 0.7, i * 6.0, j * 6.0 + 3, 2.65)
    for i in range(5):
        for j in range(4):
            add("SLB", f"S{i}{j}", 6.0, 6.0, 0.15, i * 6.0 + 3, j * 6.0 + 3, 2.925)
    for j in range(5):
        for i in range(5):
            add("WAL", f"WX{i}{j}", 5.4, 0.18, 2.3, i * 6.0 + 3, j * 6.0, 1.15)
    for i in range(6):
        for j in range(4):
            add("WAL", f"WY{i}{j}", 0.18, 5.4, 2.3, i * 6.0, j * 6.0 + 3, 1.15)
    for k in range(9):
        add("WAL", f"WI{k}", 3.0, 0.15, 2.3, 3.0 + (k % 5) * 6, 1.5 + (k % 4) * 6, 1.15)
    assert len(out) == 157
    return out


class Sampler(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.stop_flag = False
        self.max_statement = 0.0
        self.max_transaction = 0.0
        self.max_lock_waiters = 0
        self.last_active_at = time.monotonic()

    def run(self):
        while not self.stop_flag:
            row = psql(SAMPLE_SQL)
            try:
                statement, transaction, active, waiting = row.split("|")
                self.max_statement = max(self.max_statement, float(statement))
                self.max_transaction = max(self.max_transaction, float(transaction))
                self.max_lock_waiters = max(self.max_lock_waiters, int(waiting))
                if int(active) > 0:
                    self.last_active_at = time.monotonic()
            except ValueError:
                pass
            time.sleep(0.5)


def wait_background_idle(sampler, quiet=6.0, limit=1500):
    started = time.monotonic()
    time.sleep(2.5)  # 静止 1.5 秒の待ち
    while time.monotonic() - started < limit:
        if time.monotonic() - sampler.last_active_at > quiet:
            return sampler.last_active_at - started
        time.sleep(1)
    return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output")
    args = parser.parse_args()
    lines = []

    def report(text):
        print(text, flush=True)
        lines.append(text)

    since = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    api = Api()
    api.must("POST", "/api/auth/login", {"email": "owner-g@audit-g.example.com", "password": PASSWORD})
    project = api.must("POST", "/api/projects", {"name": f"一括保存785-{since}"})
    floor_id = project["floors"][0]["id"]
    payload = [m for k in range(5) for m in unit(f"U{k}-", k * 100.0)]
    code, created, elapsed = api.request("POST", f"/api/floors/{floor_id}/members/bulk", payload)
    report(f"案件 {project['id']}: 1 階に {len(created)} 部材を追加 {code} {elapsed:.2f} 秒")

    sampler = Sampler()
    sampler.start()
    settled = wait_background_idle(sampler)
    report(f"追加の裏の処理の終了まで {settled and round(settled, 1)} 秒、最長の文 {sampler.max_statement} 秒、"
           f"最長の取引 {sampler.max_transaction} 秒、ロック待ち同時 {sampler.max_lock_waiters}")

    sampler.max_statement = sampler.max_transaction = 0.0
    sampler.max_lock_waiters = 0
    items = []
    for member in created:
        field = "width" if member["type"] != "SLB" else "height"
        new = round(member[field] + 0.01, 3)
        items.append({"member_id": member["id"], "changes": {field: new}, "expected": {field: member[field]}})
    probe_ids = [created[i]["id"] for i in range(0, 785, 157)]
    code, body, elapsed = api.request("PATCH", f"/api/floors/{floor_id}/members/batch", {"items": items})
    report(f"一括 PATCH {len(items)} 件: {code} {elapsed:.2f} 秒 "
           f"更新 {body.get('updated_count') if code == 200 else body} 件")
    started_bg = time.monotonic()
    sampler.last_active_at = started_bg  # 静止の判定を一括の後から数える（前の活動で即座に終わらせない）

    # 裏の処理の間に、同じ案件の別の項目へ保存を送り続ける（行ロックと 40001 で拒否されないか）
    probe = {"stop": False, "codes": [], "max": 0.0}

    def probing():
        n = 0
        while not probe["stop"]:
            member_id = probe_ids[n % len(probe_ids)]
            n += 1
            _, seen, _ = api.request("GET", f"/api/members/{member_id}")
            code, _, took = api.request("PATCH", f"/api/members/{member_id}", {
                "changes": {"name": f"改名{n}"}, "expected": {"name": seen["name"]}})
            probe["codes"].append(code)
            probe["max"] = max(probe["max"], took)
            time.sleep(1.0)
    thread = threading.Thread(target=probing, daemon=True)
    thread.start()

    settled = wait_background_idle(sampler)
    # 名称の保存は裏の処理を予約しないので、ここまでの活動は一括の分
    probe["stop"] = True
    thread.join(timeout=60)
    sampler.stop_flag = True
    report(f"一括の後、裏の形状更新の最後の活動まで約 {settled and round(settled, 1)} 秒（静止 1.5 秒の待ちを含む）、"
           f"最長の文 {sampler.max_statement} 秒、最長の取引 {sampler.max_transaction} 秒、ロック待ち同時 {sampler.max_lock_waiters}")
    codes = probe["codes"]
    report(f"裏の処理の間の別項目の PATCH: {({c: codes.count(c) for c in sorted(set(codes))})} 最大 {probe['max']:.2f} 秒")

    wrong = psql(f"""
        SELECT count(*) FROM members m JOIN floors f ON f.id=m.floor_id
        WHERE f.project_id='{project['id']}' AND m.geometry IS NOT NULL AND m.type <> 'SLB' AND
              ABS((ST_XMax(m.geometry)-ST_XMin(m.geometry)) - ROUND(m.width::numeric,3)::float) > 0.001""")
    solid = psql(f"""SELECT count(*) FROM members m JOIN floors f ON f.id=m.floor_id
        WHERE f.project_id='{project['id']}' AND m.solid_geometry IS NOT NULL""")
    stale = psql(f"SELECT calculation_stale_at IS NOT NULL FROM projects WHERE id='{project['id']}'")
    logs = psql(f"SELECT count(*) FROM operation_logs WHERE project_id='{project['id']}' AND action_type='UPDATE'")
    report(f"輪郭の幅が保存値と違う部材 {wrong} 件、立体あり {solid} 件、要再計算の印 {stale}、UPDATE の記録 {logs} 行（一括 785＋名称の保存）")
    out = subprocess.run(["docker", "logs", "fwfix-backend", "--since", since], capture_output=True, text=True).stderr
    out += subprocess.run(["docker", "logs", "fwfix-backend", "--since", since], capture_output=True, text=True).stdout
    for needle in ("QueuePool", "statement timeout", "canceling statement", "lock timeout", "裏の形状更新に失敗",
                   "could not serialize", "Unhandled exception"):
        report(f"ログ「{needle}」 {len(re.findall(needle, out))} 件")
    if args.output:
        with open(args.output, "a", encoding="utf-8") as stream:
            stream.write("\n".join(lines) + "\n\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
