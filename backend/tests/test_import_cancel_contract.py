"""AI取込cancel APIの正直な状態・安全な一時入力cleanup。"""
import os
import tempfile
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from httpx import AsyncClient
from sqlalchemy import select, update

from src.core.security import create_access_token
from src.db.models import BackgroundTask, TaskStatus


def _cookies(user) -> dict:
    return {"access_token": create_access_token(
        user_id=user.id,
        organization_id=user.organization_id,
        role=user.role,
    )}


def _known_temp_path(task_id) -> Path:
    root = Path("/app/uploads") if os.path.exists("/app/uploads") else Path(tempfile.gettempdir())
    return root / f"import_{task_id}.tmp"


async def _task(db, org, status: TaskStatus, *, name: str | None = None):
    task = BackgroundTask(
        id=uuid4(), organization_id=org.id,
        name=name or f"ai-import-{uuid4()}", status=status,
        result={"progress": 0, "celery_task_id": f"celery-{uuid4()}"},
    )
    db.add(task)
    await db.commit()
    return task


class TestImportCancellationContract:
    async def test_pending_cancel_removes_only_known_task_input(
        self, client: AsyncClient, async_db_session, test_organization, test_user,
    ):
        task = await _task(async_db_session, test_organization, TaskStatus.PENDING)
        task_id = task.id
        known = _known_temp_path(task_id)
        known.parent.mkdir(parents=True, exist_ok=True)
        known.write_bytes(b"temporary input")
        drawing_original = known.parent / f"stored-drawing-{uuid4()}.pdf"
        drawing_original.write_bytes(b"must survive")

        with patch("src.celery_app.celery_app.control.revoke"):
            response = await client.post(
                f"/api/spatial-calc/tasks/{task_id}/cancel",
                cookies=_cookies(test_user),
            )

        assert response.status_code == 200
        body = response.json()
        assert body["data_may_be_partial"] is False
        assert body["temporary_input_removed"] is True
        assert not known.exists()
        assert drawing_original.read_bytes() == b"must survive"
        drawing_original.unlink()

        async_db_session.expire_all()
        stored = (await async_db_session.execute(
            select(BackgroundTask).where(BackgroundTask.id == task_id)
        )).scalar_one()
        assert stored.result["data_may_be_partial"] is False

    async def test_running_cancel_warns_that_saved_data_may_remain(
        self, client: AsyncClient, async_db_session, test_organization, test_user,
    ):
        task = await _task(async_db_session, test_organization, TaskStatus.RUNNING)
        task_id = task.id

        with patch("src.celery_app.celery_app.control.revoke"):
            response = await client.post(
                f"/api/spatial-calc/tasks/{task_id}/cancel",
                cookies=_cookies(test_user),
            )

        assert response.status_code == 200
        body = response.json()
        assert body["data_may_be_partial"] is True
        assert "再取込" in body["message"]
        assert "再計算" in body["message"]

        async_db_session.expire_all()
        stored = (await async_db_session.execute(
            select(BackgroundTask).where(BackgroundTask.id == task_id)
        )).scalar_one()
        assert stored.status == TaskStatus.FAILED
        assert stored.result["status"] == "cancelled"
        assert stored.result["data_may_be_partial"] is True

    async def test_terminal_task_is_returned_without_mutation(
        self, client: AsyncClient, async_db_session, test_organization, test_user,
    ):
        task = await _task(
            async_db_session, test_organization, TaskStatus.COMPLETED,
            name=f"ai-import-{uuid4()}",
        )
        original = dict(task.result)
        task_id = task.id

        response = await client.post(
            f"/api/spatial-calc/tasks/{task_id}/cancel",
            cookies=_cookies(test_user),
        )

        assert response.status_code == 200
        async_db_session.expire_all()
        stored = (await async_db_session.execute(
            select(BackgroundTask).where(BackgroundTask.id == task_id)
        )).scalar_one()
        assert stored.status == TaskStatus.COMPLETED
        assert stored.result == original

    async def test_running_calculation_warns_about_partial_updates_without_reimport(
        self, client: AsyncClient, async_db_session, test_organization, test_user,
    ):
        task = await _task(
            async_db_session,
            test_organization,
            TaskStatus.RUNNING,
            name=f"Calculate Quantities for Project {uuid4()}",
        )
        task_id = task.id

        with patch("src.celery_app.celery_app.control.revoke"):
            response = await client.post(
                f"/api/spatial-calc/tasks/{task_id}/cancel",
                cookies=_cookies(test_user),
            )

        assert response.status_code == 200
        body = response.json()
        assert body["data_may_be_partial"] is True
        assert "一部更新" in body["message"]
        assert "再計算" in body["message"]
        assert "再取込" not in body["message"]

    async def test_pending_to_running_claim_race_retries_with_fresh_state(
        self,
        client: AsyncClient,
        async_db_session,
        async_session_factory,
        test_organization,
        test_user,
        monkeypatch,
    ):
        from src.api import spatial_calc as spatial_calc_api

        task = await _task(async_db_session, test_organization, TaskStatus.PENDING)
        task_id = task.id
        original_lookup = spatial_calc_api._own_task_or_404
        lookup_count = 0

        async def lookup_then_worker_claim(db, lookup_task_id, org_id):
            nonlocal lookup_count
            loaded = await original_lookup(db, lookup_task_id, org_id)
            if lookup_count == 0:
                lookup_count += 1
                async with async_session_factory() as worker_db:
                    await worker_db.execute(
                        update(BackgroundTask)
                        .where(BackgroundTask.id == task_id)
                        .where(BackgroundTask.status == TaskStatus.PENDING)
                        .values(status=TaskStatus.RUNNING)
                    )
                    await worker_db.commit()
            return loaded

        monkeypatch.setattr(
            spatial_calc_api,
            "_own_task_or_404",
            lookup_then_worker_claim,
        )
        with patch("src.celery_app.celery_app.control.revoke") as revoke:
            response = await client.post(
                f"/api/spatial-calc/tasks/{task_id}/cancel",
                cookies=_cookies(test_user),
            )

        assert response.status_code == 200
        body = response.json()
        assert body["status"] == TaskStatus.FAILED.value
        assert body["data_may_be_partial"] is True
        assert "再取込" in body["message"]
        assert lookup_count == 1
        revoke.assert_called_once()

        async_db_session.expire_all()
        stored = (await async_db_session.execute(
            select(BackgroundTask).where(BackgroundTask.id == task_id)
        )).scalar_one()
        assert stored.status == TaskStatus.FAILED
        assert stored.result["status"] == "cancelled"
        assert stored.result["data_may_be_partial"] is True
