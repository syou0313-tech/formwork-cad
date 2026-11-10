#!/usr/bin/env python3
"""実際の AI での読取の実測（隔離環境 live_stack.py の API だけを相手にする）。

  python3 read_trial.py setup --pdf <構造図の PDF> [--name <案件名>]
  python3 read_trial.py import --page 39 --role FLOOR_PLAN --floor 2F [--mode replace]
  python3 read_trial.py import --pages 48:SCHEDULE 50:SCHEDULE 39:FLOOR_PLAN:2F ...   （複数ページを 1 回の一括取込で）
  python3 read_trial.py classify
  python3 read_trial.py usage

実 HTTP → Redis → 処理担当 の経路で、製品の一括取込（POST …/import/ai/batch）をそのまま呼ぶ。
待ち時間に上限は置かない（処理が終わるか失敗するまで待つ）。
顧客の図面と読取結果は repo に置かない。状態と結果は環境変数 FWRR_PRIVATE_DIR（権限 700 の非公開の場所）へ書く。
送り先は 127.0.0.1:8841〜8849 だけ。
"""
import argparse
import collections
import datetime
import http.cookiejar
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid

ALLOWED_BASE = re.compile(r"^http://127\.0\.0\.1:884[1-9]$")
STATE_DIR = Path(os.environ.get("FWQO_STATE_DIR") or Path.home() / ".cache" / "formwork-cad-fwqo")
PRIVATE = Path(os.environ.get("FWRR_PRIVATE_DIR") or STATE_DIR / "trial")
XFF = "198.51.100.75"
# 階の基準の高さ（m・1FL を 0 とする）。構造図の伏図の注記（2FL=1FL+5,000 など）から。
FLOORS = [("基礎", -0.4), ("1F", 0.0), ("2F", 5.0), ("3F", 9.5), ("4F", 14.0), ("RF", 18.5)]
# 1 百万トークンあたりの米ドル（製品の局所試験の見積りが使っている値。請求書では未確認）
PRICE = {"claude-fable-5-1": (10.0, 50.0), "claude-sonnet-5-5": (2.0, 10.0)}


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


class Api:
    def __init__(self):
        cred = json.loads((STATE_DIR / "credentials.json").read_text())
        if not ALLOWED_BASE.match(cred["base"]):
            raise SystemExit(f"隔離環境以外には送りません: {cred['base']}")
        self.base, self.cred = cred["base"], cred
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.login()

    def login(self):
        code, payload = self.request("POST", "/api/auth/login",
                                     {"email": self.cred["email"], "password": self.cred["password"]}, relogin=False)
        if code != 200:
            raise SystemExit(f"ログインできません: {code}")

    def request(self, method, path, body=None, raw=None, ctype=None, timeout=900, relogin=True):
        headers = {"X-Forwarded-For": XFF}
        data = None
        if body is not None:
            data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
        if raw is not None:
            data, headers["Content-Type"] = raw, ctype
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=timeout) as res:
                text, code = res.read(), res.status
        except urllib.error.HTTPError as err:
            text, code = err.read(), err.code
        if code == 401 and relogin:
            self.login()
            return self.request(method, path, body, raw, ctype, timeout, relogin=False)
        try:
            return code, json.loads(text)
        except ValueError:
            return code, text[:300].decode("utf-8", "replace")

    def must(self, method, path, body=None, ok=(200, 201, 202), **kw):
        code, payload = self.request(method, path, body, **kw)
        if code not in ok:
            raise SystemExit(f"{method} {path} が {code} を返しました: {str(payload)[:500]}")
        return payload


def private_write(name, data):
    PRIVATE.mkdir(parents=True, exist_ok=True)
    PRIVATE.chmod(0o700)
    path = PRIVATE / name
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1, default=str) + "\n")
    path.chmod(0o600)
    return path


def load_state():
    path = PRIVATE / "trial-state.json"
    if not path.exists():
        raise SystemExit("先に setup を実行してください")
    return json.loads(path.read_text())


def setup(args):
    api = Api()
    project = api.must("POST", "/api/projects", {"name": args.name, "quantity_basis": "design"})
    pid = project["id"]
    detail = api.must("GET", f"/api/projects/{pid}")
    floors = {f["name"]: f["id"] for f in detail.get("floors", [])}
    for name, elevation in ([] if args.plain else FLOORS):
        if name not in floors:
            created = api.must("POST", f"/api/projects/{pid}/floors", {"name": name, "elevation": elevation})
            floors[name] = created["id"]
    content = Path(args.pdf).read_bytes()
    boundary = uuid.uuid4().hex
    raw = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{Path(args.pdf).name}"\r\n'
           "Content-Type: application/octet-stream\r\n\r\n").encode() + content + f"\r\n--{boundary}--\r\n".encode()
    drawing = api.must("POST", f"/api/projects/{pid}/drawings", raw=raw,
                       ctype=f"multipart/form-data; boundary={boundary}")
    state = {"project_id": pid, "floors": floors, "drawing_id": drawing["id"], "page_count": drawing["page_count"],
             "created_at_utc": now(), "base": api.base}
    private_write("trial-state.json", state)
    print(json.dumps({"project": pid[:8], "floors": sorted(floors), "pages": drawing["page_count"]}, ensure_ascii=False))


def wait_task(api, task_id, label):
    """終わるまで待つ（上限なし）。進み具合の文が変わった時だけ表示する"""
    started, last = time.time(), None
    while True:
        code, task = api.request("GET", f"/api/spatial-calc/tasks/{task_id}")
        if code != 200:
            print(f"[{label}] 状態を読めません: {code}", flush=True)
            time.sleep(20)
            continue
        result = task.get("result") or {}
        line = (task.get("status"), result.get("phase"), result.get("progress"), result.get("message"))
        if line != last:
            print(f"[{label}] {int(time.time() - started):>5}秒 {line[0]} {line[1] or ''} {line[2] if line[2] is not None else ''}% "
                  f"{str(line[3] or '')[:150]}", flush=True)
            last = line
        if str(task.get("status")).upper() in ("COMPLETED", "FAILED", "CANCELLED"):
            return task, time.time() - started
        time.sleep(15)


def summarize_members(members):
    by_type = collections.Counter(m.get("type") for m in members)
    names = collections.Counter(m.get("name") for m in members)
    return {"total": len(members), "by_type": dict(by_type.most_common()),
            "distinct_names": len(names), "top_names": dict(names.most_common(25))}


def run_import(args):
    api = Api()
    state = load_state()
    pid = state["project_id"]
    plan = []
    if args.pages:
        for item in args.pages:
            parts = item.split(":")
            entry = {"page": int(parts[0]), "role": parts[1]}
            if len(parts) > 2:
                entry["floor_id"] = state["floors"][parts[2]]
            plan.append(entry)
    else:
        entry = {"page": args.page, "role": args.role}
        if args.floor:
            entry["floor_id"] = state["floors"][args.floor]
        plan.append(entry)
    default_floor = next((p["floor_id"] for p in plan if p.get("floor_id")), state["floors"]["1F"])
    label = "+".join(f"p{p['page']}" for p in plan)
    started_utc = now()
    accepted = api.must("POST", f"/api/projects/{pid}/floors/{default_floor}/import/ai/batch",
                        {"drawing_id": state["drawing_id"], "mode": args.mode, "pages": plan})
    task, elapsed = wait_task(api, accepted["task_id"], label)
    floors_members = {}
    for name, fid in state["floors"].items():
        payload = api.must("GET", f"/api/floors/{fid}/members")
        if payload.get("total"):
            floors_members[name] = payload["members"]
    schedules = api.request("GET", f"/api/projects/{pid}/schedules")[1]
    record = {"label": label, "plan": [{"page": p["page"], "role": p["role"]} for p in plan], "mode": args.mode,
              "started_at_utc": started_utc, "finished_at_utc": now(), "elapsed_seconds": round(elapsed, 1),
              "task": task, "members": floors_members, "schedules": schedules}
    path = private_write(f"trial-{label}-{datetime.datetime.now().strftime('%H%M%S')}.json", record)
    result = task.get("result") or {}
    summary = {"label": label, "status": task.get("status"), "elapsed_seconds": round(elapsed, 1),
               "message": result.get("message"),
               "pages": [{k: p.get(k) for k in ("page", "role", "status", "member_count", "saved", "error", "error_code",
                                                 "message", "schedule_count") if k in p}
                         for p in (result.get("pages") or [])],
               "members": {name: summarize_members(ms) for name, ms in floors_members.items()},
               "schedule_rows": (schedules.get("total") if isinstance(schedules, dict) else None),
               "saved_to": str(path)}
    print(json.dumps(summary, ensure_ascii=False, indent=1))


def classify(args):
    api = Api()
    state = load_state()
    started = now()
    accepted = api.must("POST", f"/api/projects/{state['project_id']}/drawings/{state['drawing_id']}/classify-pages")
    task, elapsed = wait_task(api, accepted["task_id"], "classify")
    path = private_write(f"classify-{datetime.datetime.now().strftime('%H%M%S')}.json",
                         {"started_at_utc": started, "elapsed_seconds": round(elapsed, 1), "task": task})
    pages = (task.get("result") or {}).get("pages") or []
    roles = collections.Counter(p.get("role") for p in pages)
    print(json.dumps({"status": task.get("status"), "elapsed_seconds": round(elapsed, 1), "roles": dict(roles),
                      "failed": [p["page"] for p in pages if not p.get("ok")], "saved_to": str(path)}, ensure_ascii=False))
    for p in pages:
        print(f"  p{p['page']:>3} {str(p.get('role')):<15} {p.get('confidence')}  {p.get('floor_label') or '':<4} {p.get('title') or ''}")


def usage(args):
    """処理担当と API の記録から、1 要求ごとの使用量と所要時間を集める（費用は目安）"""
    names = subprocess.run(["docker", "ps", "--format", "{{.Names}}"], capture_output=True, text=True).stdout.split()
    rows = []
    for name in names:
        if not re.match(r"^fwrr-stack-[0-9a-f]{8}-(worker|api)$", name):
            continue
        logs = subprocess.run(["docker", "logs", name], capture_output=True, text=True)
        for line in (logs.stdout + logs.stderr).splitlines():
            m = re.search(r"\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d).*AI usage: model=(\S+) stop_reason=(\S+) complete=(\S+) "
                          r"elapsed=([\d.]+)s image_bytes=(\d+) usage=(\{.*\})", line)
            if m:
                u = json.loads(m.group(7))
                price = PRICE.get(m.group(2))
                inp = u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0) + u.get("cache_creation_input_tokens", 0)
                cost = None if not price else round((inp * price[0] + u.get("output_tokens", 0) * price[1]) / 1e6, 4)
                rows.append({"at_utc": m.group(1), "model": m.group(2), "stop": m.group(3), "elapsed_s": float(m.group(5)),
                             "input": inp, "output": u.get("output_tokens"), "usd_estimate": cost})
    rows.sort(key=lambda r: r["at_utc"])
    for r in rows:
        print(f"{r['at_utc']}  {r['model']:<18} {r['stop']:<11} {r['elapsed_s']:>7.1f}秒  入力 {r['input']:>7}  出力 {r['output']:>6}  約 {r['usd_estimate']} 米ドル")
    total = round(sum(r["usd_estimate"] or 0 for r in rows), 4)
    print(json.dumps({"requests": len(rows), "usd_estimate_total": total,
                      "seconds_total": round(sum(r["elapsed_s"] for r in rows), 1)}, ensure_ascii=False))
    private_write("usage.json", {"at_utc": now(), "rows": rows, "usd_estimate_total": total})


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p_setup = sub.add_parser("setup")
    p_setup.add_argument("--pdf", required=True)
    p_setup.add_argument("--name", default="読取の実測（隔離）")
    p_setup.add_argument("--plain", action="store_true", help="階を足さない（新しい案件の 1F だけ＝利用者の初期状態）")
    p_import = sub.add_parser("import")
    p_import.add_argument("--page", type=int)
    p_import.add_argument("--role", default="FLOOR_PLAN", choices=["FLOOR_PLAN", "SCHEDULE"])
    p_import.add_argument("--floor")
    p_import.add_argument("--pages", nargs="+", help="頁:役割[:階] の並び")
    p_import.add_argument("--mode", default="replace", choices=["replace", "append"])
    sub.add_parser("classify")
    sub.add_parser("usage")
    args = parser.parse_args()
    {"setup": setup, "import": run_import, "classify": classify, "usage": usage}[args.command](args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
