"""合成した保存記録を、通常の照合・帳票検査と隔離試験用DBで確認する。"""

import asyncio
from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest
from openpyxl import load_workbook
from reportlab.pdfgen.canvas import Canvas

from src.api import reading_v2_view as api
from src.config import settings
from src.core.security import create_access_token
from src.db.models import Drawing, Project, TaskStatus, User
from src.services.harness_v2 import (
    answer_loop, gates, pipeline, pipeline_s11, rerun, rerun_source, s0_intake, s11_reports, s11_stage, saved_run,
)
from test_harness_v2_pipeline_view import building


def make_report(out, last):
    models = s11_reports.format_reports(last["数量"], [])
    models["社内向け"].update(段ごとの門の数=[], 質問と答え=[], 参考=[])
    files = s11_stage._write_reports(models, out / "S11-帳票")
    last["帳票"] = models
    last["測定"] = {"帳票のファイル": files, "帳票の発行行": len(models["社内向け"]["明細"]), "測定": {"仮": 1}}
    measure = last["通しの測定"]
    measure.update({"門": gates.PROVISIONAL, "計算と帳票の測定": last["測定"]})
    pipeline.save_json(out / "S11-測定.json", {**measure, "帳票の検証": pipeline_s11.inspect_reports(out, measure)})


@pytest.fixture
def run(tmp_path, monkeypatch):
    out, work = tmp_path / "results", tmp_path / "work"
    out.mkdir()
    pdf = tmp_path / "2頁.pdf"
    canvas = Canvas(str(pdf))
    canvas.showPage()
    canvas.drawString(20, 100, "test")
    canvas.save()
    fingerprint = sha256(pdf.read_bytes()).hexdigest()
    drawing = Drawing(id=uuid4(), filename=pdf.name, path=str(pdf), content_sha256=fingerprint,
                      mime="application/pdf", page_count=2, size_bytes=pdf.stat().st_size)
    monkeypatch.setattr(settings, "READING_V2_SAVED_RUN", str(out))
    monkeypatch.setattr(settings, "READING_V2_SAVED_WORK", str(work))
    monkeypatch.setattr(settings, "READING_V2_PILOT_REPLY", "")
    data = building()
    for question in [*data[3]["questions"], *data[10]["questions"]]:
        question["受ける形"] = {"選んだ": "候補の一つ"}
    truth = s0_intake.save_truth({"source_sha256": fingerprint, "pages": [
        {"page": i, "size_pt": [600, 800], "figures": []} for i in (1, 2)]}, out)
    data[0]["受付の写し"] = Path(truth["path"]).name
    make_report(out, data[11])
    prev = {}
    for index, value in enumerate(data):
        stage = f"S{index}"
        value.update({"原本の指紋": fingerprint, "答える相手": "指定の提供元", "質問の記録": [],
                      "上流の版": pipeline.stage_versions(prev)})
        prev[stage] = value
        pipeline.save_json(out / f"{stage}.json", value)
    answer_loop.write_json(answer_loop.answers_path(out), {})
    rerun_source.write_descriptor(out, fingerprint)
    return SimpleNamespace(out=out, work=work, pdf=pdf, drawing=drawing, digest=fingerprint, task_id=uuid4(),
                           replay=rerun_source.replay_dir(out), data=data)


def attach(run):
    return asyncio.run(saved_run.connect(run.drawing, run.digest, run.task_id))


@pytest.mark.parametrize("problem", ["指紋", "元が異なる", "原本変更", "前の版", "再生の代役",
                                     "再生の差し替え", "元に代役", "別の保存先", "帳票", "同じ合計の別明細",
                                     "同じ合計の別PDF", "別の数量", "段のリンク", "受付の破損", "受付の別原図", "受付の頁数"])
def test_mismatch_cannot_be_connected(run, problem):
    if problem == "原本変更":
        run.pdf.write_bytes(b"%PDF-new")
    elif problem == "元が異なる":
        run.drawing.content_sha256 = run.digest = "d" * 64
    elif problem == "受付の破損":
        (run.out / run.data[0]["受付の写し"]).write_bytes(b"invalid")
    elif problem == "受付の別原図":
        other = s0_intake.save_truth({"source_sha256": "a" * 64}, run.out)
        Path(other["path"]).replace(run.out / run.data[0]["受付の写し"])
    elif problem == "受付の頁数":
        run.drawing.page_count = 3
    elif problem == "同じ合計の別PDF":
        other = run.out.parent / "other"
        run.data[11]["数量"][0]["値"]["符号"] = "OTHER"
        make_report(other, run.data[11])
        name = "S11-帳票/S11-社内向け.pdf"
        (run.out / name).write_bytes((other / name).read_bytes())
    elif problem == "別の数量":
        run.data[11]["数量"][0]["値"]["符号"] = "OTHER"
        pipeline.save_json(run.out / "S11.json", run.data[11])
    elif problem == "同じ合計の別明細":
        path = run.out / "S11-帳票" / "S11-社内向け.xlsx"
        workbook = load_workbook(path)
        workbook["Details"]["A2"] = "different"
        workbook.save(path)
        workbook.close()
    elif problem == "帳票":
        (run.out / "S11-帳票" / "S11-社内向け.pdf").write_bytes(b"broken")
    elif problem == "別の保存先":
        path = run.out / rerun_source.DESCRIPTOR
        body = json.loads(path.read_bytes())
        body[rerun.SOURCE_KEY]["再生元"] = str(run.out)
        pipeline.save_json(path, body)
    elif problem == "段のリンク":
        path = run.out / "S2.json"
        path.rename(run.out / "alias.json")
        path.symlink_to(run.out / "alias.json")
    elif problem.startswith("再生"):
        path = run.replay / "S3.json"
        body = json.loads(path.read_bytes())
        if problem == "再生の代役":
            body["元の答える相手"] = "代役:normal"
        else:
            body["質問の記録"] = [{"試行": []}]
        pipeline.save_json(path, body)
    else:
        value = run.data[2]
        value.update({"指紋": {"原本の指紋": "d" * 64}, "前の版": {"上流の版": {}},
                      "元に代役": {"答える相手": "代役:normal"}}[problem])
        pipeline.save_json(run.out / "S2.json", value)
    with pytest.raises((ValueError, OSError)):
        attach(run)


def test_wait_message_identifies_verification_stage_and_allows_reopening(run):
    task = SimpleNamespace(status=TaskStatus.PENDING, result={"pilot": {"drawing_id": str(run.drawing.id)}})
    assert "画面を閉じても" in api._connection(task)["message"]
    task.status = TaskStatus.RUNNING
    messages = []

    async def progress(step):
        task.result["step"] = step
        state = api._connection(task)
        assert state["status"] == "running" and state["drawing_id"] == str(run.drawing.id)
        messages.append(state["message"])

    asyncio.run(saved_run.connect(run.drawing, run.digest, run.task_id, progress=progress))
    assert all("画面を閉じても" in m and "数分" in m for m in messages)
    assert "12段目" in messages[11] and "集計" in messages[-2] and "社内帳票" in messages[-1]


def test_verified_older_calculation_reports_remain_reviewable_with_replay_warning(run, monkeypatch):
    last = run.data[11]
    last["計算記録の版"] = 3
    last["質問の記録"] = [{"記録": {"番号": "review"}, "指示文": {"型": "Q12"},
                       "試行": [{"番号": "review", "再生不一致": "指示文", "理由": rerun.NO_RECORDED_ANSWER,
                               "応答": {"error_code": rerun.NO_RECORDED_ANSWER}}]}]
    pipeline.save_json(run.out / "S11.json", last)
    rerun_source.write_descriptor(run.out, run.digest)
    monkeypatch.setattr(s11_stage, "CALCULATION_RECORD_VERSION", 4)
    result = attach(run)
    notice = saved_run.availability(result)
    assert notice["取得可能"] and "再生指示文の不一致が1件" in notice["理由"]
    with saved_run.open_report(result, run.task_id, "pdf") as stream:
        assert stream.read() == (run.out / "S11-帳票" / "S11-社内向け.pdf").read_bytes()
    assert rerun.replay_misses(run.out, ["S11"]) == ["review"]


def test_work_cannot_consume_modified_inputs_or_duplicate_a_running_attempt(run):
    result = attach(run)
    result[rerun.KEY] = {"状態": rerun.RUNNING, "回": "a"}
    started = rerun.mark_started(result, "a")
    assert rerun.mark_started(started, "a") is None
    pipeline.save_json(run.replay / "S11.json", {"答える相手": "代役:normal"})
    with pytest.raises(saved_run.Rejected):
        saved_run.execute(result, run.task_id, run.pdf.read_bytes())
    assert not (run.work / str(run.task_id)).exists()


def test_success_and_failure_never_change_source_or_previous_reports(run, monkeypatch):
    result = attach(run)
    original = run.out / "S11-帳票" / "S11-社内向け.xlsx"
    original_bytes = original.read_bytes()
    result["view_summary"]["版"] += 1
    assert not saved_run.availability(result)["取得可能"]
    destinations = []

    def loop(pdf, out, summary, answers, *, view_out, **options):
        destinations.append(out)
        assert out != run.out and (out / "S10.json").resolve() == run.out / "S10.json"
        assert options["replay"] == str(run.replay)
        last = json.loads((out / "S11.json").read_bytes())
        last["数量"][0]["値"]["㎡"] += 1
        make_report(out, last)
        pipeline.save_json(out / "S11.json", last)
        if len(destinations) == 2:
            return {"終了値": 3, "理由": str(out)}
        view_out.mkdir()
        pipeline.save_json(view_out / answer_loop.VIEW_FILE, summary)
        return {"終了値": 0, "流した段": [{"段": "S11"}]}

    monkeypatch.setattr(answer_loop, "run_answer_loop", loop)
    done = saved_run.execute(result, run.task_id, run.pdf.read_bytes())
    assert done["状態"] == rerun.DONE
    result.update(done)
    assert saved_run.availability(result)["取得可能"]
    with saved_run.open_report(result, run.task_id, "xlsx") as stream:
        updated_bytes = stream.read()
    assert updated_bytes != original_bytes
    failed = saved_run.execute(result, run.task_id, run.pdf.read_bytes())
    assert failed["状態"] == rerun.FAILED and str(run.work) not in failed["理由"]
    assert original.read_bytes() == original_bytes and not destinations[1].exists()
    with saved_run.open_report(result, run.task_id, "xlsx") as stream:
        assert stream.read() == updated_bytes
    (destinations[0] / "S11-帳票" / "S11-社内向け.xlsx").write_bytes(original_bytes)
    with pytest.raises(saved_run.Rejected):
        saved_run.open_report(result, run.task_id, "xlsx")


@pytest.mark.asyncio
async def test_saved_run_rejects_writes_by_viewers_or_after_approval(
        run, real_client, auth_cookies, async_session_factory, test_organization, monkeypatch):
    client = real_client
    client.cookies.update(auth_cookies)
    project_id = UUID((await client.post("/api/projects", json={"name": "承認済み"})).json()["id"])
    base = f"/api/projects/{project_id}/reading-v2-view"
    monkeypatch.setattr(settings, "DEBUG", True)
    monkeypatch.setattr(settings, "MIGRATION_ENV", "development")
    monkeypatch.setattr(settings, "READING_V2_PILOT_PROJECT", project_id)
    async with async_session_factory() as db:
        viewer = User(id=uuid4(), organization_id=test_organization.id, email="viewer@example.test",
                      hashed_password="unused", role="viewer")
        run.drawing.project_id = project_id
        db.add_all([viewer, run.drawing])
        await db.commit()
    token = create_access_token(user_id=viewer.id, organization_id=viewer.organization_id, role=viewer.role)
    client.cookies.update({"access_token": token})
    stamp = {"fingerprint": run.digest, "revision": 1}
    for code in (403, 409):
        assert (await client.post(base + "/connect", json={"drawing_id": str(run.drawing.id)})).status_code == code
        assert (await client.post(base + "/rerun", json=stamp)).status_code == code
        assert (await client.post(base + "/questions/1/answer", json={**stamp, "answer": "abc"})).status_code == code
        if code == 403:
            async with async_session_factory() as db:
                project = await db.get(Project, project_id)
                project.settings = {"status": "approved"}
                await db.commit()
            client.cookies.update(auth_cookies)
    assert (await client.get(base + "/connection")).json()["status"] == "idle"


@pytest.mark.asyncio
async def test_connection_answers_rerun_and_download_are_scoped_to_one_drawing_and_revision(
        run, real_client, auth_cookies, other_auth_cookies, async_session_factory, async_db_engine, monkeypatch):
    client = real_client
    client.cookies.update(auth_cookies)
    project = (await client.post("/api/projects", json={"name": "保存記録の照合"})).json()["id"]
    base = f"/api/projects/{project}/reading-v2-view"
    async with async_session_factory() as db:
        run.drawing.project_id = UUID(project)
        db.add(run.drawing)
        await db.commit()
    monkeypatch.setattr(settings, "DEBUG", True)
    monkeypatch.setattr(settings, "MIGRATION_ENV", "development")
    monkeypatch.setattr(settings, "READING_V2_PILOT_PROJECT", UUID(project))
    # 作業処理も必ずこの試験専用の接続を使用する。
    monkeypatch.setattr(settings, "DATABASE_URL", async_db_engine.url.render_as_string(hide_password=False))
    dispatch = Mock()
    monkeypatch.setattr(api.run_saved_task, "apply_async", dispatch)
    flags = (await client.get(f"/api/projects/{project}")).json()
    assert flags["reading_v2_saved"] and not flags["reading_v2_pilot"]
    body = {"drawing_id": str(run.drawing.id)}
    assert (await client.get(base + "/connection")).json()["status"] == "idle"
    assert (await client.post(base + "/connect", json={**body, "path": str(run.out)})).status_code == 422
    assert (await client.post(base + "/connect", json={"drawing_id": str(uuid4())})).status_code == 404
    for _ in range(2):
        response = await client.post(base + "/connect", json=body)
        assert response.status_code == 202 and response.json()["status"] == "pending"
    dispatch.assert_called_once()
    args = dispatch.call_args.kwargs["args"]
    await asyncio.to_thread(api.run_saved_task.run, *args)
    assert (await client.get(base + "/connection")).json()["status"] == "completed"
    assert (await client.post(base + "/connect", json={"drawing_id": str(uuid4())})).status_code == 409
    status = (await client.get(f"/api/spatial-calc/tasks/{args[0]}")).json()
    assert status["result"] is None
    summary = (await client.get(base)).json()
    assert summary["原図"] == {"図面の番号": body["drawing_id"], "ファイル名": run.pdf.name}
    assert summary["社内帳票"]["取得可能"] and str(run.out) not in json.dumps(summary)
    stamp = {"fingerprint": run.digest, "revision": 1}
    for suffix in ("xlsx", "pdf"):
        response = await client.get(base + "/report/" + suffix, params=stamp)
        assert response.content == (run.out / "S11-帳票" / f"S11-社内向け.{suffix}").read_bytes()
    assert (await client.get(base + "/report/pdf", params={**stamp, "fingerprint": "f"})).status_code == 409
    client.cookies.update(other_auth_cookies)
    for url in ("", "/connection", "/report/xlsx"):
        assert (await client.get(base + url, params=stamp)).status_code == 404
    assert (await client.post(base + "/connect", json=body)).status_code == 404
    client.cookies.update(auth_cookies)
    number = summary["問い"][0]["番号"]
    answer = await client.post(f"{base}/questions/{number}/answer", json={**stamp, "answer": "採る"})
    assert answer.status_code == 200, answer.text
    assert answer.json()["版"] == 2 and not answer.json()["社内帳票"]["取得可能"]
    assert (await client.get(base + "/report/pdf", params=stamp)).status_code == 409
    assert (await client.post(base + "/rerun", json=stamp)).status_code == 409
    stamp["revision"] = 2
    assert (await client.get(base + "/report/pdf", params=stamp)).status_code == 409
    assert (await client.post(base + "/rerun")).status_code == 422
    monkeypatch.setattr(api.run_rerun_task, "apply_async", dispatch)
    assert (await client.post(base + "/rerun", json=stamp)).status_code == 202
    assert (await client.post(base + "/rerun", json=stamp)).status_code == 409
    monkeypatch.setattr(answer_loop, "run_answer_loop", lambda *a, **kw: {"終了値": 3})
    await asyncio.to_thread(api.run_rerun_task.run, *dispatch.call_args.kwargs["args"])
    assert (await client.get(base + "/rerun")).json()["流し直し"]["状態"] == rerun.FAILED
    assert (await client.get(base)).json() == answer.json()
    assert (await client.get(base + "/report/pdf", params=stamp)).status_code == 409
    assert (await client.post(base + "/rerun", json=stamp)).status_code == 202

    def successful_loop(pdf, out, summary, answers, *, view_out, **kwargs):
        last = json.loads((out / "S11.json").read_bytes())
        last["数量"][0]["値"]["㎡"] += 1
        make_report(out, last)
        pipeline.save_json(out / "S11.json", last)
        view_out.mkdir()
        saved_run.pipeline_view.make_view(out, view_out, "test")
        return {"終了値": 0, "流した段": [{"段": "S11"}]}

    monkeypatch.setattr(answer_loop, "run_answer_loop", successful_loop)
    await asyncio.to_thread(api.run_rerun_task.run, *dispatch.call_args.kwargs["args"])
    updated = (await client.get(base)).json()
    assert updated["版"] == 3 and updated["社内帳票"]["取得可能"]
    assert (await client.get(base + "/report/xlsx", params=stamp)).status_code == 409
    stamp["revision"] = 3
    report = await client.get(base + "/report/xlsx", params=stamp)
    assert report.status_code == 200
    assert report.content == next(run.work.glob("*/run-*/results/S11-帳票/S11-社内向け.xlsx")).read_bytes()
    run.pdf.write_bytes(b"changed")
    assert (await client.get(base)).status_code == 409
    monkeypatch.setattr(settings, "DEBUG", False)
    assert (await client.get(base + "/connection")).status_code == 404
