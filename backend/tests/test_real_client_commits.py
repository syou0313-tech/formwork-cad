"""数量に効く入口を、本物と同じ形の client で通す（2026-11-15・反省の台帳 21・完成の条件 4「失わない」）。

本物の get_db は要求ごとに新しい取引を開き、要求の終わりで確定せずに閉じる。今までの試験の client は試験の取引を開いたまま
API に渡すので、確定されずに消える変更（要再計算の印など）も試験から見えてしまい、commit の順の誤りが落ちなかった
（2026-11-14 実画面で見つけた答えの API の誤り・9fb4039 で直した）。

ここでは `real_client`（要求ごとの取引）で呼び、`read_back`（別の取引）で読み直して、印・設定・記録・処理の行が残る事を見る。
種のデータは呼ぶ前に commit する。入口ごとに 1〜2 件:
- 積算の設定の保存（PUT /api/projects/{id}）
- 見張りの答え（PUT /watch/answers・答えると数量が変わる問い）
- 見張りの「直す」と「取り消す」（POST /watch/fixes・/watch/fixes/{id}/undo）
- 再計算の依頼（POST /calculation/recalc・処理担当へは送らない）
- 承認（POST /approve）
"""
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from sqlalchemy import select

from src.db.models import BackgroundTask, Member, OperationLog, Project, TaskStatus
from src.services.watches.fixes import SETTING_FIXES
from tests.test_lowest_column_geometry import _column, _geometry, _project as _column_project, _ring
from tests.test_projects import _approval_payload, _seed_approvable_project
from tests.test_watch_fixes_api import _fix_row, _project as _beam_project, _url


async def _project_after(read_back, project_id) -> Project:
    async with read_back() as db:
        return (await db.execute(select(Project).where(Project.id == project_id))).scalar_one()


async def _logs_after(read_back, project_id) -> list[OperationLog]:
    async with read_back() as db:
        return (await db.execute(select(OperationLog).where(OperationLog.project_id == project_id)
                                 .order_by(OperationLog.seq))).scalars().all()


async def test_settings_save_keeps_the_value_the_stale_mark_and_the_log(
        real_client, read_back, async_db_session, test_organization, test_user, auth_cookies):
    project = Project(id=uuid4(), name="設定の保存", organization_id=test_organization.id, created_by=test_user.id)
    async_db_session.add(project)
    await async_db_session.commit()
    response = await real_client.put(f"/api/projects/{project.id}", cookies=auth_cookies,
                                     json={"settings": {"lowest_column_bottom": "floor"}})
    assert response.status_code == 200, response.text
    stored = await _project_after(read_back, project.id)
    assert stored.settings["lowest_column_bottom"] == "floor"
    assert stored.calculation_stale_at is not None and "最下階の柱" in (stored.calculation_stale_reason or "")
    assert [log.action_type for log in await _logs_after(read_back, project.id)] == ["SETTINGS_UPDATE"]


async def test_watch_answer_that_changes_quantities_keeps_the_answer_the_stale_mark_and_the_log(
        real_client, read_back, async_db_session, test_organization, test_user, auth_cookies):
    """天端が 2 通りの柱の問いに答える（答えると数量が変わる問い）。印が要求の終わりで消えると、次の再計算がキャッシュで
    省かれて答えが数量に効かない（2026-11-14 の誤り）。直す前の watch.py（4201810）ではこの試験が落ちる"""
    db = async_db_session
    project, floor = await _column_project(db, test_organization, test_user, {})
    column = _column(floor)
    beams = _ring(floor)
    east = next(b for b in beams if b.name == "FG-E")
    east.pos_z, east.height = (-0.65 - 1.5 / 2), 1.5
    await _geometry(db, project, [column] + beams)
    await db.commit()
    project_id = project.id
    watch = (await real_client.get(f"/api/projects/{project_id}/watch", cookies=auth_cookies)).json()
    row = next(r for r in watch["suspicions"] if r["key"] == "lowest_column:mixed_tops:1F")
    response = await real_client.put(f"/api/projects/{project_id}/watch/answers", cookies=auth_cookies, json={
        "answers": [{"key": row["key"], "answer": "lowest", "fingerprint": row["fingerprint"]}]})
    assert response.status_code == 200, response.text
    stored = await _project_after(read_back, project_id)
    assert stored.calculation_stale_reason == "最下階の柱の答え"
    assert stored.settings["watch_answers"][row["key"]]["answer"] == "lowest"
    assert [log.action_type for log in await _logs_after(read_back, project_id)] == ["SETTINGS_UPDATE"]
    # 答えを外す → 印・答え・記録が残る
    response = await real_client.put(f"/api/projects/{project_id}/watch/answers", cookies=auth_cookies, json={
        "answers": [{"key": row["key"], "answer": None}]})
    assert response.status_code == 200, response.text
    stored = await _project_after(read_back, project_id)
    assert row["key"] not in (stored.settings.get("watch_answers") or {})
    assert len(await _logs_after(read_back, project_id)) == 2


async def test_watch_fix_and_undo_keep_the_members_the_record_and_the_stale_mark(
        real_client, read_back, async_db_session, test_organization, test_user, auth_cookies):
    project, ids = await _beam_project(async_db_session, test_organization, test_user)
    row = _fix_row((await real_client.get(_url(project), cookies=auth_cookies)).json())
    response = await real_client.post(_url(project, "/fixes"), cookies=auth_cookies,
                                      json={"key": row["key"], "fingerprint": row["fingerprint"]})
    assert response.status_code == 200, response.text
    async with read_back() as db:
        fixed = (await db.execute(select(Member).where(Member.id == ids["FG4B"]))).scalar_one()
        assert fixed.pos_z == -0.75 and fixed.is_confirmed is False
    stored = await _project_after(read_back, project.id)
    assert stored.calculation_stale_at is not None
    (record,) = stored.settings[SETTING_FIXES]
    logs = await _logs_after(read_back, project.id)
    assert any(log.target_table == "members" and log.target_id == ids["FG4B"] for log in logs)
    # 取り消す → 部材が戻り、記録に取り消しの時刻が残る
    response = await real_client.post(_url(project, f"/fixes/{record['id']}/undo"), cookies=auth_cookies)
    assert response.status_code == 200, response.text
    async with read_back() as db:
        restored = (await db.execute(select(Member).where(Member.id == ids["FG4B"]))).scalar_one()
        assert restored.pos_z == -0.5
    stored = await _project_after(read_back, project.id)
    assert stored.settings[SETTING_FIXES][0]["undone_at"]
    assert len(await _logs_after(read_back, project.id)) > len(logs)


async def test_recalculation_request_keeps_the_pending_task_row(
        real_client, read_back, async_db_session, test_organization, test_user, auth_cookies):
    """処理担当へは送らない（送る所を差し替える）。受け付けた処理の行が、要求の後も残っている事"""
    project = Project(id=uuid4(), name="再計算の依頼", organization_id=test_organization.id, created_by=test_user.id,
                      settings={"status": "draft"})
    async_db_session.add(project)
    await async_db_session.commit()
    with (
        patch("src.services.snapshot_service.SnapshotService.build_project_data",
              new=AsyncMock(return_value={"floors": [], "schema_version": 2})),
        patch("src.tasks.calculation_tasks.calculate_project_geometries") as celery_task,
    ):
        response = await real_client.post(f"/api/projects/{project.id}/calculation/recalc", cookies=auth_cookies)
    assert response.status_code == 202, response.text
    task_id = response.json()["task_id"]
    async with read_back() as db:
        row = (await db.execute(select(BackgroundTask).where(
            BackgroundTask.name == f"Calculate Quantities for Project {project.id}"))).scalar_one()
    assert str(row.id) == task_id and row.status == TaskStatus.PENDING
    assert row.result["celery_task_id"] == response.json()["celery_task_id"]
    celery_task.apply_async.assert_called_once()


async def test_approval_keeps_the_status_the_locks_and_the_log(
        real_client, read_back, async_db_session, test_organization, test_user, auth_cookies):
    project, _floor, members = await _seed_approvable_project(async_db_session, test_organization, test_user)
    await async_db_session.commit()
    payload = await _approval_payload(real_client, project.id, auth_cookies, 1.0)
    response = await real_client.post(f"/api/projects/{project.id}/approve", cookies=auth_cookies, json=payload)
    assert response.status_code == 200, response.text
    stored = await _project_after(read_back, project.id)
    assert (stored.settings or {}).get("status") == "approved"
    async with read_back() as db:
        locked = (await db.execute(select(Member.is_locked_by_approval).where(
            Member.id.in_([m.id for m in members])))).scalars().all()
    assert locked and all(locked)
    assert "APPROVE" in [log.action_type for log in await _logs_after(read_back, project.id)]
