#!/usr/bin/env python3
# 画面の取込の手順（ImportWizard.tsx）と同じ順に API を呼ぶ。接続先は隔離環境の 8824 だけ
import json, sys, time, urllib.request, urllib.error, http.cookiejar, uuid, pathlib
BASE = "http://127.0.0.1:8824"; XFF = "198.51.100.130"
pdf, name, floor_name, elev = sys.argv[1], sys.argv[2], sys.argv[3], float(sys.argv[4])
op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
def req(m, p, body=None, raw=None, ctype="application/json", t=300):
    d = raw if raw is not None else (None if body is None else json.dumps(body).encode())
    r = urllib.request.Request(BASE + p, data=d, method=m, headers={"Content-Type": ctype, "X-Forwarded-For": XFF})
    try:
        with op.open(r, timeout=t) as res: x, c = res.read(), res.status
    except urllib.error.HTTPError as e: x, c = e.read(), e.code
    try: return c, json.loads(x)
    except ValueError: return c, x[:300].decode("utf-8", "replace")
print(req("POST", "/api/auth/login", {"email": "owner-c@audit-c.example.com", "password": "Audit-Local-2026!"})[0], flush=True)
c, p = req("POST", "/api/projects", {"name": name}); pid, fid = p["id"], p["floors"][0]["id"]
print("project", pid, "floor", fid, flush=True)
print("settings", req("PUT", f"/api/projects/{pid}", {"quantity_basis": "shop"})[0], flush=True)
data = pathlib.Path(pdf).read_bytes(); b = uuid.uuid4().hex
raw = (f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="{name}.pdf"\r\nContent-Type: application/pdf\r\n\r\n').encode() + data + f'\r\n--{b}--\r\n'.encode()
c, d = req("POST", f"/api/projects/{pid}/drawings", raw=raw, ctype=f"multipart/form-data; boundary={b}"); print("upload", c, str(d)[:200], flush=True); did = d["id"]
c, k = req("POST", f"/api/projects/{pid}/drawings/{did}/classify-pages"); print("classify", c, str(k)[:200], flush=True)
tid = k.get("task_id")
while tid:
    c, t = req("GET", f"/api/spatial-calc/tasks/{tid}")
    if t.get("status") in ("COMPLETED", "FAILED"): print("classify", t.get("status"), str(t.get("result"))[:400], flush=True); break
    time.sleep(3)
c, j = req("POST", f"/api/projects/{pid}/floors/{fid}/import/ai/batch", {"drawing_id": did, "mode": "replace", "pages": [{"page": 1, "role": "FLOOR_PLAN", "floor_id": fid}]}); print("batch", c, str(j)[:200], flush=True)
tid = j["task_id"]
while True:
    c, t = req("GET", f"/api/spatial-calc/tasks/{tid}")
    if t.get("status") in ("COMPLETED", "FAILED"): break
    time.sleep(3)
print("取込", t.get("status"), json.dumps(t.get("result"), ensure_ascii=False)[:3000], flush=True)
print("IDS", json.dumps({"pid": pid, "fid": fid, "did": did}), flush=True)
