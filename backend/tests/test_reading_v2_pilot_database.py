"""試験用のデータベースで、案件・組織をまたいだ利用を防ぐことを確かめる。"""

import pytest


@pytest.mark.asyncio
async def test_pilot_is_opt_in_and_scoped_to_the_project_and_organization(
    real_client, auth_cookies, other_auth_cookies, monkeypatch,
):
    from uuid import UUID

    from src.config import settings

    real_client.cookies.update(auth_cookies)
    first = await real_client.post("/api/projects", json={"name": "開発用"})
    second = await real_client.post("/api/projects", json={"name": "通常用"})
    assert first.status_code == second.status_code == 200
    project_id, other_id = first.json()["id"], second.json()["id"]
    base = f"/api/projects/{project_id}/reading-v2-pilot"
    assert (await real_client.get(base)).status_code == 404

    monkeypatch.setattr(settings, "DEBUG", True)
    monkeypatch.setattr(settings, "MIGRATION_ENV", "development")
    monkeypatch.setattr(settings, "READING_V2_PILOT_PROJECT", UUID(project_id))
    monkeypatch.setattr(settings, "READING_V2_PILOT_REPLY", "/sample/reply.json")
    assert (await real_client.get(base)).json() == {"reading": None, "pilot": None}
    assert (await real_client.get(f"/api/projects/{project_id}")).json()["reading_v2_pilot"] is True
    assert (await real_client.get(f"/api/projects/{other_id}")).json()["reading_v2_pilot"] is False
    assert (await real_client.get(f"/api/projects/{other_id}/reading-v2-pilot")).status_code == 404

    real_client.cookies.update(other_auth_cookies)
    assert (await real_client.get(base)).status_code == 404
    assert (await real_client.post(f"{base}/answer", json={"revision": 1, "action": "confirm"})).status_code == 404

    real_client.cookies.update(auth_cookies)
    monkeypatch.setattr(settings, "DEBUG", False)
    assert (await real_client.get(base)).status_code == 404


@pytest.mark.asyncio
async def test_approved_pilot_project_rejects_every_write_with_409(
    real_client, auth_cookies, async_session_factory, test_organization, monkeypatch,
):
    """承認済みの開発用案件では、読取 v2 の書く口5本が実際の要求で 409（承認の理由）になる（2026-12-07 L8）

    未承認でも読み取りが無ければ 409（図面取込から…）になるので、完了した読み取りと表示用のまとめを置き、
    返る理由が承認であること・記録が変わらず仕事も作られないことまで見る。
    """
    from uuid import UUID, uuid4

    from sqlalchemy import func, select

    from src.api.deps import APPROVED_STATUS
    from src.config import settings
    from src.db.models import BackgroundTask, Drawing, Floor, Project, TaskStatus
    from src.services.harness_v2 import ui_pilot

    real_client.cookies.update(auth_cookies)
    created = await real_client.post("/api/projects", json={"name": "承認済みの開発用"})
    assert created.status_code == 200
    project_id = UUID(created.json()["id"])
    fingerprint = "f" * 64
    async with async_session_factory() as db:
        project = await db.get(Project, project_id)
        project.settings = {**(project.settings or {}), "status": APPROVED_STATUS}
        floor = Floor(id=uuid4(), project_id=project_id, name="1F", elevation=0.0)
        drawing = Drawing(id=uuid4(), project_id=project_id, filename="pilot.pdf",
                          mime="application/pdf", size_bytes=10, page_count=1,
                          path="/tmp/pilot-not-a-real-file.pdf", content_sha256=fingerprint)
        pilot = {"drawing_id": str(drawing.id), "sha256": fingerprint, "revision": 1,
                 "source": {"状態": "仮", "番号": "C1"}}
        summary = {"版": 1, "原本の指紋": fingerprint, "行": [], "数": {"開いている問い": 1},
                   "問い": [{"番号": "Q1", "状態": "開いている", "入力の型": "I3", "候補": ["C1"]}]}
        task = BackgroundTask(id=uuid4(), organization_id=test_organization.id,
                              name=f"{ui_pilot.READ_TASK_PREFIX}{project_id}",
                              status=TaskStatus.COMPLETED,
                              result={"pilot": pilot, "view_summary": summary,
                                      "view_answers": [{"番号": "Q1", "入力": {"選んだ": "C1"}}]})
        db.add_all([floor, drawing, task])
        await db.commit()
        task_id, floor_id, drawing_id = task.id, floor.id, drawing.id

    monkeypatch.setattr(settings, "DEBUG", True)
    monkeypatch.setattr(settings, "MIGRATION_ENV", "development")
    monkeypatch.setattr(settings, "READING_V2_PILOT_PROJECT", project_id)
    monkeypatch.setattr(settings, "READING_V2_PILOT_REPLY", "/sample/reply.json")
    # 読む口は承認済みでも開いている（記録に届くことの確かめ）
    assert (await real_client.get(f"/api/projects/{project_id}/reading-v2-view")).status_code == 200

    pilot_base = f"/api/projects/{project_id}/reading-v2-pilot"
    view_base = f"/api/projects/{project_id}/reading-v2-view"
    writes = [
        (f"{view_base}/questions/Q1/answer", {"fingerprint": fingerprint, "revision": 1, "answer": "C1"}),
        (f"{view_base}/rerun", None),
        (f"{pilot_base}/start", {"drawing_id": str(drawing_id), "floor_id": str(floor_id)}),
        (f"{pilot_base}/answer", {"revision": 1, "action": "confirm"}),
        (f"{pilot_base}/calculate", {"revision": 1}),
    ]
    for url, body in writes:
        response = await real_client.post(url, json=body)
        assert response.status_code == 409, (url, response.text)
        assert "承認" in response.text, (url, response.text)

    async with async_session_factory() as db:
        kept = await db.get(BackgroundTask, task_id)
        assert kept.result["view_summary"] == summary and kept.result["pilot"] == pilot
        assert "流し直し" not in kept.result and len(kept.result["view_answers"]) == 1
        count = await db.scalar(select(func.count()).select_from(BackgroundTask).where(
            BackgroundTask.organization_id == test_organization.id))
        assert count == 1, "承認済みの案件で読み取り・計算の仕事が作られました"
