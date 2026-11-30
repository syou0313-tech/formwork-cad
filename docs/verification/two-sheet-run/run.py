#!/usr/bin/env python3
"""隔離環境の起動、2 頁の一括取込から帳票までの検証、片付けを個別に実行する。"""
import argparse
from collections import Counter
import http.cookiejar
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import time
import urllib.error
import urllib.request
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
TOOLS = (
    "first-run", "2026-11-21-wall-questions-ui", "completion-condition-1",
    "answer-shelf", "2026-11-11-real-reading", "2026-11-14-lowest-column",
)


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


class Api:
    def __init__(self, url):
        self.url = url
        self.opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
        )

    def call(self, method, path, body=None, *, pdf=None, binary=False):
        headers = {}
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body).encode()
        if pdf is not None:
            boundary = secrets.token_hex(16)
            headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
            data = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="two-sheets.pdf"\r\n'
                    f"Content-Type: application/pdf\r\n\r\n").encode() + pdf + f"\r\n--{boundary}--\r\n".encode()
        request = urllib.request.Request(self.url + "/api" + path, data=data, headers=headers, method=method)
        try:
            with self.opener.open(request, timeout=90) as response:
                content = response.read()
        except urllib.error.HTTPError as error:
            detail = "" if path == "/auth/login" else error.read().decode(errors="replace")[:500]
            raise RuntimeError(f"{method} {path}: HTTP {error.code} {detail}") from None
        return content if binary else json.loads(content)

    def task(self, path, body=None):
        task_id = self.call("POST", path, body)["task_id"]
        deadline = time.monotonic() + 240
        while time.monotonic() < deadline:
            task = self.call("GET", f"/spatial-calc/tasks/{task_id}")
            state = task["status"].upper()
            if state == "COMPLETED":
                return task["result"]
            require(state not in {"FAILED", "CANCELLED", "CANCELED"}, f"{path}: {state} {task.get('result')}")
            time.sleep(2)
        raise RuntimeError(f"{path}: 処理担当の終了を待てませんでした")


def flow(runner, engine, out):
    log_file = out / "requests.jsonl"
    with (out / "run-started").open("x"):
        pass
    pdf = subprocess.check_output([
        "docker", "run", "--rm", "--pull", "never", "--network", "none", "--entrypoint", "python",
        "--mount", f"type=bind,source={HERE},target=/tool,readonly",
        "--mount", f"type=bind,source={runner.HERE},target=/first-run,readonly",
        engine.IMAGE, "-B", "/tool/make_pdf.py",
    ])
    email = f"two-sheets-{secrets.token_hex(5)}@example.invalid"
    password = secrets.token_urlsafe(20)
    seed = runner.USER_CODE.replace("EMAIL_", json.dumps(email)).replace("PASSWORD_", json.dumps(password))
    seeded = subprocess.run(["docker", "exec", "-i", engine.N["api"], "python", "-B", "-"],
                            input=seed, text=True, capture_output=True)
    require(seeded.returncode == 0, "隔離環境で試験利用者の作成に失敗")
    api = Api(engine.wait_health())
    api.call("POST", "/auth/login", {"email": email, "password": password})
    project = api.call("POST", "/projects", {"name": "合成図面2頁の通し", "quantity_basis": "design"})
    path = f"/projects/{project['id']}"
    existing = {floor["name"]: floor["id"] for floor in api.call("GET", path)["floors"]}
    foundation = api.call("POST", path + "/floors", {"name": "基礎", "elevation": -0.6})
    floors = [foundation["id"], existing["1F"]]
    drawing = api.call("POST", path + "/drawings", pdf=pdf)
    require(drawing["page_count"] == 2, "2 頁の図面が保存されていません")
    classified = api.task(path + f"/drawings/{drawing['id']}/classify-pages")
    pages = [(row["page"], row.get("role"), row.get("title")) for row in classified["pages"]]
    require(pages == [(1, "FLOOR_PLAN", "基礎伏図"), (2, "FLOOR_PLAN", "土間伏図")],
            f"頁の判定が違います: {pages}")
    print(f"頁の判定 {pages}", flush=True)
    imported = api.task(path + f"/floors/{floors[0]}/import/ai/batch", {
        "drawing_id": drawing["id"], "mode": "replace",
        "pages": [{"page": page, "role": role, "floor_id": floor}
                  for (page, role, _), floor in zip(pages, floors, strict=True)],
    })
    page_results = [(row["page"], row["status"], row.get("members_created")) for row in imported["pages"]]
    require(page_results == [(1, "done", 8), (2, "done", 1)] and not any(
        row.get("partial") for row in imported["pages"]), f"取込結果が違います: {imported['pages']}")
    print(f"取込 {page_results}", flush=True)

    def questions(stage):
        payload = api.call("GET", path + "/questions")
        require(not payload["failed_sources"], "質問の取得に失敗した入口があります")
        summary = payload["summary"]
        print(f"質問（{stage}） 全部 {summary['total']}・答えが要る {summary['open']}・"
              f"推奨なし {summary['open_without_recommended']}", flush=True)
        return payload["questions"]

    questions("取込直後")

    def members(floor):
        return api.call("GET", f"/floors/{floor}/members")["members"]

    reviews = {
        "F1": (-0.6, "基礎伏図の F1 1500×1500×600・天端 GL-600 と通り芯の交点"),
        "FG1": (-0.1, "基礎伏図の FG1 400×800・天端 GL-100 と通り芯の間"),
        "S1": (-0.1, "土間伏図の S1 4000×3000・厚150・天端 GL-100 と土間の矩形"),
    }
    for page, floor, expected in zip((1, 2), floors, ({"F1": 4, "FG1": 4}, {"S1": 1}), strict=True):
        api.call("GET", f"/floors/{floor}/reading-review")
        found = members(floor)
        require(Counter(member["name"] for member in found) == expected
                and all(member["source_page"] == page and member["source_drawing_id"] == drawing["id"]
                        for member in found), f"{page} 頁の部材の出どころが違います")
        for member in found:
            status = member["input_status"]
            if status["is_confirmed"]:
                continue
            endpoint = f"/members/{member['id']}"
            top, note = reviews[member["name"]]
            review = {"basis": "design", "note": note, "dimensions_checked": True, "position_checked": True,
                      "level_reference": "top", "level_value_m": top, "level_datum": "floor"}
            saved = api.call("PATCH", endpoint, {
                "changes": {"properties": {"input_review": review}},
                "expected": {"properties": {"input_review": (member["properties"] or {}).get("input_review")}},
            })["input_status"]
            require(saved["can_confirm"], f"{member['name']} の入力確認の前提: {saved['issues']}")
            updated = api.call("PATCH", endpoint, {
                "changes": {}, "expected": {}, "confirm_input": True,
                "expected_input_fingerprint": saved["input_fingerprint"],
            })
            require(updated["input_status"]["is_confirmed"], f"{member['name']} の入力確認が保存されていません")

    def question(stage):
        row = next((row for row in questions(stage) if row["id"] == "settings:slab_beam_contact"), None)
        require(row is not None and row["count"] == 1, "土間の後打ちの質問がありません")
        return row

    require(question("回答前")["state"] == "default", "土間の後打ちの質問が既定の状態にありません")
    api.call("PUT", path, {"settings": {"slab_beam_contact": "keep"}})
    require(question("回答後")["state"] == "done", "土間の後打ちの回答が反映されていません")
    print("読取確認 9 件・土間の後打ちの質問 1 件に回答", flush=True)
    readiness = api.call("GET", path + "/readiness")
    settings = next(item for item in readiness["items"] if item["key"] == "calculation_settings")
    require(settings["settings"]["slab_beam_contact"]["value"] == "keep" and "後打ち" in settings["hint_ja"],
            "積算前の前提のまとめに後打ちの回答がありません")
    print(f"積算前の前提 {settings['hint_ja']}", flush=True)
    calculated = api.task(path + "/calculation/recalc")
    require(str(calculated.get("status")).lower() in {"success", "completed"}, f"積算結果: {calculated}")
    counts = []
    for page, floor in enumerate(floors, start=1):
        found = members(floor)
        require(all(member["input_status"]["is_confirmed"] for member in found), "入力確認が残っていません")
        require(all((member.get("concrete_volume") or 0) > 0 for member in found), f"{page} 頁に体積未計算があります")
        if page == 1:
            require(all((member.get("formwork_area") or 0) > 0 for member in found), "基礎伏図に面積未計算があります")
        else:
            require(len(found) == 1 and found[0]["bottom_face_policy"] == "exclude"
                    and found[0]["formwork_area"] == 0 and found[0]["concrete_volume"] == 1.8,
                    "土間の底面の扱い、または 4 × 3 × 0.15 m の体積が違います")
        counts.append(len(found))
    require(counts == [8, 1], f"積算後の部材件数が違います: {counts}")
    print(f"積算済み {counts}・土間は底面除外、型枠 0 ㎡・体積 1.8 m³", flush=True)
    questions("積算後")

    xlsx = api.call("GET", path + "/export/internal-breakdown", binary=True)
    with zipfile.ZipFile(io.BytesIO(xlsx)) as book:
        require(book.testzip() is None and "xl/workbook.xml" in book.namelist()
                and "xl/worksheets/sheet1.xml" in book.namelist(), "Excel が壊れています")
    (out / "breakdown.xlsx").write_bytes(xlsx)
    print(f"breakdown.xlsx: {len(xlsx)} bytes", flush=True)
    report = api.call("GET", path + "/export/audit-report", binary=True)
    require(report.startswith(b"%PDF-") and report.rstrip().endswith(b"%%EOF"), "PDF が壊れています")
    (out / "audit-report.pdf").write_bytes(report)
    print(f"audit-report.pdf: {len(report)} bytes", flush=True)
    kinds = [json.loads(line)["kind"] for line in log_file.read_text().splitlines()]
    require(kinds == ["layout-1", "layout-2"], f"代役への要求が違います: {kinds}")
    print(f"代役の応答 {kinds}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("up", "run", "down"))
    parser.add_argument("commit")
    parser.add_argument("out", type=Path)
    parser.add_argument("--runbooks", help="対象版に初回の道具がない時だけ、道具が入っている参照を指定")
    args = parser.parse_args()
    out = args.out.resolve()
    require(not out.is_relative_to(ROOT), "出力先はリポジトリの外に置いてください")
    if args.stage == "up":
        out.mkdir(mode=0o700)
    require(out.is_dir() and out.stat().st_mode & 0o077 == 0, "出力先の権限を 700 にしてください")
    commit = subprocess.check_output(["git", "-C", ROOT, "rev-parse", "--verify", f"{args.commit}^{{commit}}"],
                                     text=True).strip()
    folder = out / "tools"
    if args.stage == "up":
        folder.mkdir()
        archive = subprocess.check_output(["git", "-C", ROOT, "archive", args.runbooks or commit,
                                           *(f"docs/verification/{file}" for file in TOOLS), "backend/src/services/breakdown_axes.py"])
        subprocess.run(["tar", "-x", "-C", folder], input=archive, check=True)
    path = Path(folder) / "docs/verification/first-run/run_first_run.py"
    spec = importlib.util.spec_from_file_location("first_run", path)
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    engine = runner.E
    runner.ROOT = ROOT
    runner.SCRATCH = engine.SCRATCH = out
    engine.STATE, engine.RESULT = out / "state.json", out / "engine-result.json"
    if args.stage == "up":
        engine.PREFIX = "fwtwo-" + secrets.token_hex(5) + "-"
        (out / "prefix").write_text(engine.PREFIX)
        (out / "uploads").mkdir(mode=0o700)
    else:
        engine.PREFIX = (out / "prefix").read_text()
        require(re.fullmatch(r"fwtwo-[0-9a-f]{10}-", engine.PREFIX), "隔離環境の識別子が不正です")
        require(engine.load_state()["commit"] == commit, "起動時と対象版が異なります")
    engine.NET = engine.PREFIX + "net"
    engine.N = {key: engine.PREFIX + key for key in ("db", "redis", "api", "worker")}
    engine.UPLOADS = out / "uploads"
    if args.stage == "up":
        original_base = runner.base

        def base(cpus, log_dir):
            options = original_base(cpus, log_dir)
            options[options.index(f"type=bind,source={runner.HERE / 'standin'},target=/standin,readonly")] = (
                f"type=bind,source={HERE / 'standin'},target=/standin,readonly")
            return options + ["--mount", f"type=bind,source={runner.HERE},target=/first-run,readonly"]

        runner.base = base
        try:
            runner.up(commit, out)
        except BaseException:
            engine.down()
            raise
    elif args.stage == "run":
        flow(runner, engine, out)
    else:
        engine.down()
        cleanup = engine.load_state()["down"]
        require(not cleanup["containers_left"] and not cleanup["networks_left"] and cleanup["public_unchanged"]
                and cleanup["compose_is_public_six"], f"隔離環境の片付けを確認できません: {cleanup}")


if __name__ == "__main__":
    os.umask(0o077)
    main()
