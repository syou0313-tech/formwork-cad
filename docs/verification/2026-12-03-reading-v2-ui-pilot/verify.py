"""保存結果と完成した帳票から、数量・保留・再開を確かめる。隔離環境だけで実行する。"""

from http.cookiejar import CookieJar
import json
from pathlib import Path
import subprocess
import sys
import time
from urllib import error, request

from openpyxl import load_workbook

from isolated import capacity


def main(out):
    capacity()
    name = (out / "project-name.txt").read_text().strip()
    if not name.startswith("fwpilot-"):
        raise ValueError("隔離環境だけを対象にしてください")
    compose = ["docker", "compose", "-p", name, "-f", str(out / "compose.json")]
    origin = (out / "api-origin.txt").read_text().strip()
    credentials = json.loads((out / "credentials.json").read_text())
    project = json.loads((out / "pilot.json").read_text())["project"]
    project_url = f"/api/projects/{project}"
    pilot_url = project_url + "/reading-v2-pilot"
    session = request.build_opener(request.HTTPCookieProcessor(CookieJar()))

    def api(path, payload=None, *, status=200):
        req = request.Request(origin + path, data=None if payload is None else json.dumps(payload).encode(),
                              headers={"Content-Type": "application/json"})
        try:
            with session.open(req, timeout=10) as response:
                assert response.status == status
                return json.load(response) if response.headers.get_content_type() == "application/json" else response.read()
        except error.HTTPError as exc:
            if exc.code != status:
                raise
            return json.load(exc)

    for filename, area, volume, mark in (
        ("provisional.xlsx", 6.6, 0.9, "確定していない（仮 1 件）"),
        ("unknown.xlsx", None, None, "確定していない（未確認・未計算あり）"),
        ("submission.xlsx", 6.9, 0.99, "確定"),
    ):
        workbook = load_workbook(out / filename, read_only=False, data_only=True)
        summary, details = workbook["Summary"], workbook["Details"]
        assert summary["B2"].value == area and summary["B3"].value == volume
        assert details["D2"].value == area and details["E2"].value == volume
        assert mark in summary["B4"].value
        if area is None:
            assert "未計算" in [cell.value for cell in details[2]]
        if filename == "submission.xlsx":
            assert "開発用" in details.oddHeader.center.text
        workbook.close()

    for filename, label, area in (
        ("provisional.pdf", "開発用の仮帳票", "6.6"), ("submission.pdf", "開発用（合成図面）", "6.9"),
    ):
        rendered = subprocess.check_output(["pdftotext", "-layout", str(out / filename), "-"], text=True)
        assert label in rendered and area in rendered

    api("/api/auth/login", credentials)
    state = api(pilot_url)
    revision = state["pilot"]["revision"]
    assert state["can_submit"] and state["quantity"]["値"]["㎡"] == 6.9
    assert [row["action"] for row in state["pilot"]["history"]] == ["unknown", "correct", "confirm"]
    assert all(not floor["members"] for floor in api(project_url)["floors"])
    assert api(pilot_url + "/report/submission/xlsx?revision=2", status=409)
    assert api(pilot_url + "/answer", {"revision": 2, "action": "confirm"}, status=409)

    # 新規の隔離処理担当だけを一時停止し、依頼の重複と再開後の保存を確かめる。
    capacity()
    subprocess.run([*compose, "stop", "worker"], check=True)
    try:
        payload = {"revision": revision}
        pending = api(pilot_url + "/calculate", payload, status=202)
        repeated = api(pilot_url + "/calculate", payload, status=202)
        assert pending["task_id"] == repeated["task_id"]
        queued = api(pilot_url)
        assert queued["calculation"]["status"] == "PENDING" and not queued["can_submit"]
        assert api(pilot_url + f"/report/submission/pdf?revision={revision}", status=409)
    finally:
        # 容量に触れた場合は、停止中の隔離処理担当と待機中のチェックポイントを保持する。
        capacity()
        subprocess.run([*compose, "start", "worker"], check=True)
    for _ in range(60):
        state = api(pilot_url)
        task = state["calculation"]
        if task["status"] in ("COMPLETED", "FAILED"):
            break
        time.sleep(1)
    assert task["task_id"] == pending["task_id"] and task["status"] == "COMPLETED"
    assert state["can_submit"] and state["quantity"]["値"]["㎡"] == 6.9
    assert api(pilot_url + f"/report/submission/pdf?revision={revision}").startswith(b"%PDF-")
    print(json.dumps({"xlsx": 3, "pdf": 2, "members_written": 0, "history": 3,
                      "stale_requests_rejected": 2, "jobs_queued": 1, "jobs_resumed": 1,
                      "area_m2": [6.6, None, 6.9], "volume_m3": [0.9, None, 0.99]}))


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
