#!/usr/bin/env python3
"""1 部材の立体計算の失敗を、実際の経路（画面・HTTP → Redis → 処理担当 → 帳票）で確かめる（2026-11-11・確認 2-1）。

  python3 failure_e2e.py setup               # 合成の案件を作る（失敗する組 1 つ＋ふつうの部材 3 つ）。案件 ID を出す
  node check-calc-ui.cjs <画面の URL> <案件 ID> <DB のコンテナ名> <結果 JSON>     # 画面から積算を起動（警告の通知を記録）
  python3 failure_e2e.py verify <出力の場所>  # 積算の読み出しと、帳票 4 種（Excel・PDF・内訳書・根拠書）を取り出して確かめる

失敗する形は試験（backend/tests/test_geometry_failure_continues.py）と同じ: 壁（5 × 0.2 × 3）の中に、壁を貫かない
小さい部材（0.4 × 0.1 × 1）が丸ごと入る。壁の差分が内側に閉じた空洞になり、立体計算が失敗する。

確かめること:
  - 計算は「警告つきで完了」になり、失敗した壁の名前と件数が結果に出る（処理は失敗で終わらない）
  - 失敗した壁は「計算の対象外（未計算）」として読み出され、数量を持たない（0 として足さない）
  - ほかの部材は計算済みで、合計はその部材だけの合計
  - 帳票（Excel・PDF）にも、失敗した壁が計算済みの数量として出ない

隔離環境 live_stack.py の API だけを相手にする。部材はすべて合成（顧客のデータは使わない）。AI は使わない。
"""
import json
import subprocess
import sys
import urllib.request
from pathlib import Path

from read_trial import XFF, Api, now

NAME = "立体計算の失敗 1 件（隔離・合成）"
IMAGE = "formwork-cad-backend:constraints-check-20261110"
MEMBERS = [
    # 失敗する組: 壁の中に、壁を貫かない小さい部材が丸ごと入る
    dict(name="W1", type="WAL", width=5, depth=0.2, height=3, x=0, y=0, z=1.5),
    dict(name="C1", type="COL", width=0.4, depth=0.1, height=1, x=0, y=0, z=1.5),
    # 離れた所の、ふつうに計算できる部材（柱が壁を貫く・壁だけ）
    dict(name="W2", type="WAL", width=4, depth=0.2, height=3, x=20, y=5, z=1.5),
    dict(name="C2", type="COL", width=0.6, depth=0.6, height=3, x=20, y=5, z=1.5),
    dict(name="W3", type="WAL", width=3, depth=0.2, height=3, x=40, y=5, z=1.5),
]


def setup():
    api = Api()
    project = api.must("POST", "/api/projects", {"name": NAME, "quantity_basis": "design"})
    pid = project["id"]
    floors = api.must("GET", f"/api/projects/{pid}").get("floors") or []
    floor = next((f for f in floors if f["name"] == "1F"), None) or api.must(
        "POST", f"/api/projects/{pid}/floors", {"name": "1F", "elevation": 0.0})
    body = [dict(name=m["name"], type=m["type"], width=m["width"], depth=m["depth"], height=m["height"],
                 pos_x=m["x"], pos_y=m["y"], pos_z=m["z"], offset_x=m["x"], offset_y=m["y"], offset_z=m["z"])
            for m in MEMBERS]
    created = api.must("POST", f"/api/floors/{floor['id']}/members/bulk", body)
    saved = {m["name"]: [m["pos_x"], m["pos_y"], m["pos_z"]] for m in created}
    print(json.dumps({"project_id": pid, "floor_id": floor["id"], "members": len(created), "saved_positions": saved},
                     ensure_ascii=False))


def fetch(api, path, target):
    """帳票（バイナリ）を取り出して保存する。大きさ（バイト）を返す"""
    request = urllib.request.Request(api.base + path, headers={"X-Forwarded-For": XFF}, method="GET")
    with api.opener.open(request, timeout=600) as response:
        assert response.status == 200, (path, response.status)
        payload = response.read()
    target.write_bytes(payload)
    target.chmod(0o600)
    return len(payload)


READ_FILES = r'''
import json, sys
from openpyxl import load_workbook
from pypdf import PdfReader
out = {}
for name in sys.argv[1:]:
    path = "/data/" + name
    if name.endswith(".xlsx"):
        rows = []
        for sheet in load_workbook(path, data_only=True).worksheets:
            for row in sheet.iter_rows(values_only=True):
                cells = ["" if c is None else str(c) for c in row]
                if any(cells):
                    rows.append([sheet.title] + cells)
        out[name] = rows
    else:
        out[name] = [line for page in PdfReader(path).pages for line in (page.extract_text() or "").splitlines()
                     if line.strip()]
print(json.dumps(out, ensure_ascii=False))
'''


def verify(out_dir):
    out = Path(out_dir)
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    api = Api()
    projects = api.must("GET", "/api/projects")
    rows = projects if isinstance(projects, list) else projects.get("items") or projects.get("projects") or []
    pid = next(p["id"] for p in rows if p["name"] == NAME)
    tasks = api.must("GET", f"/api/projects/{pid}/calculation")
    by_name = {d.get("name") or d.get("member_name"): d for d in tasks.get("details") or []}
    record = {"at_utc": now(), "project_id": pid, "checks": {}, "details": {}}
    for name, d in by_name.items():
        record["details"][name] = {k: d.get(k) for k in ("type", "calculation_status", "formwork_area", "concrete_volume",
                                                         "area_source", "calculation_errors", "has_error")}
    failed, others = by_name["W1"], [by_name[n] for n in ("C1", "W2", "C2", "W3")]
    checks = record["checks"]
    checks["failed_wall_is_not_calculated"] = failed.get("calculation_status") != "calculated"
    checks["failed_wall_has_no_adopted_quantity"] = not failed.get("formwork_area") and not failed.get("concrete_volume")
    checks["others_calculated"] = all(d.get("calculation_status") == "calculated" and (d.get("formwork_area") or 0) > 0
                                      for d in others)
    total = round(sum(float(d.get("formwork_area") or 0) for d in others), 2)
    record["sum_of_others"] = total
    record["total_formwork_area"] = tasks.get("total_formwork_area")
    checks["total_is_sum_of_calculated_members"] = abs(float(tasks.get("total_formwork_area") or 0) - total) <= 0.005
    record["completion_status"] = (tasks.get("completion") or {}).get("status")
    checks["completion_is_partial"] = record["completion_status"] == "partial"

    files = {"excel.xlsx": f"/api/projects/{pid}/export/excel", "report.pdf": f"/api/projects/{pid}/export/pdf",
             "breakdown.xlsx": f"/api/projects/{pid}/export/internal-breakdown",
             "audit.pdf": f"/api/projects/{pid}/export/audit-report"}
    record["files"] = {name: fetch(api, path, out / name) for name, path in files.items()}
    # 帳票の中身は、製品のイメージの中の道具（openpyxl・pypdf）で読む（網なし・読み取り専用）
    text = subprocess.run(
        ["docker", "run", "--rm", "--pull", "never", "--network", "none", "--read-only", "--tmpfs", "/tmp",
         "-v", f"{out}:/data:ro", "-i", "--entrypoint", "python", IMAGE, "-", *files],
        input=READ_FILES, capture_output=True, text=True, check=True).stdout
    contents = json.loads(text.splitlines()[-1])
    area = f"{float(failed.get('formwork_area') or 0):.2f}"
    record["exports"] = {}
    for name, lines in contents.items():
        flat = [" | ".join(line) if isinstance(line, list) else line for line in lines]
        mentions = [line for line in flat if "W1" in line]
        record["exports"][name] = {"lines": len(flat), "mentions_of_failed_wall": mentions[:6],
                                   "says_not_calculated": any(("未計算" in line or "対象外" in line or "計算でき" in line)
                                                              for line in mentions)}
    (out / "exports-text.json").write_text(json.dumps(contents, ensure_ascii=False, indent=1))
    (out / "exports-text.json").chmod(0o600)
    record["passed"] = all(checks.values())
    (out / "failure-e2e.json").write_text(json.dumps(record, ensure_ascii=False, indent=1))
    print(json.dumps(record, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command == "setup":
        setup()
    elif command == "verify" and len(sys.argv) == 3:
        verify(sys.argv[2])
    else:
        sys.exit(__doc__)
