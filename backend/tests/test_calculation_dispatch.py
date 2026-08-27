"""積算再計算APIのCeleryディスパッチ契約。"""

import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import psycopg2
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.api.deps import get_db
from src.db.models import BackgroundTask, Project, Snapshot, TaskStatus
from src.main import app


async def _create_project(db, organization_id, user_id) -> Project:
    project = Project(
        id=uuid4(),
        name="積算ディスパッチ検証",
        organization_id=organization_id,
        created_by=user_id,
        settings={"status": "draft"},
    )
    db.add(project)
    await db.commit()
    return project


def _sync_dsn(async_db_engine) -> str:
    return async_db_engine.url.set(drivername="postgresql").render_as_string(
        hide_password=False,
    )


def _read_task_at_publish(dsn: str, task_record_id: str) -> tuple[str, dict]:
    with psycopg2.connect(dsn) as conn, conn.cursor() as cursor:
        cursor.execute(
            "SELECT status, result FROM background_tasks WHERE id = %s",
            (task_record_id,),
        )
        row = cursor.fetchone()
    assert row is not None, "Celery publishより前にBackgroundTaskが永続化されていません"
    return row


def _finish_task_before_publish_response(
    dsn: str,
    task_record_id: str,
    status: TaskStatus,
) -> None:
    with psycopg2.connect(dsn) as conn, conn.cursor() as cursor:
        cursor.execute(
            "UPDATE background_tasks SET status = %s WHERE id = %s",
            (status.value, task_record_id),
        )


async def _task_for_project(db, project_id: UUID) -> BackgroundTask:
    return (await db.execute(
        select(BackgroundTask)
        .where(
            BackgroundTask.name == f"Calculate Quantities for Project {project_id}",
        )
        .execution_options(populate_existing=True)
    )).scalar_one()


async def _tasks_for_project(db, organization_id, project_id: UUID) -> list[BackgroundTask]:
    return (await db.execute(
        select(BackgroundTask)
        .where(BackgroundTask.organization_id == organization_id)
        .where(
            BackgroundTask.name == f"Calculate Quantities for Project {project_id}",
        )
        .order_by(BackgroundTask.created_at, BackgroundTask.id)
        .execution_options(populate_existing=True)
    )).scalars().all()


async def test_success_persists_known_celery_id_before_publish_and_returns_202(
    client,
    async_db_session,
    async_db_engine,
    test_organization,
    test_user,
    auth_cookies,
):
    project = await _create_project(
        async_db_session,
        test_organization.id,
        test_user.id,
    )
    project_id = project.id
    dsn = _sync_dsn(async_db_engine)
    observed: dict[str, object] = {}
    real_commit = async_db_session.commit
    real_execute = async_db_session.execute
    commit_spy = AsyncMock(wraps=real_commit)
    execute_spy = AsyncMock(wraps=real_execute)

    def observe_publish(*, args, kwargs, task_id):
        observed["celery_task_id"] = task_id
        observed["task_record_id"] = kwargs["task_record_id"]
        observed["commit_count"] = commit_spy.await_count
        observed["execute_count"] = execute_spy.await_count
        status, result = _read_task_at_publish(dsn, kwargs["task_record_id"])
        assert status == TaskStatus.PENDING.value
        assert result["celery_task_id"] == task_id
        assert args == (str(project_id),)

    with (
        patch.object(async_db_session, "commit", commit_spy),
        patch.object(async_db_session, "execute", execute_spy),
        patch(
            "src.services.snapshot_service.SnapshotService.build_project_data",
            new=AsyncMock(return_value={"floors": [], "schema_version": 2}),
        ),
        patch("src.tasks.calculation_tasks.calculate_project_geometries") as celery_task,
    ):
        celery_task.apply_async.side_effect = observe_publish
        response = await client.post(
            f"/api/projects/{project_id}/calculation/recalc",
            cookies=auth_cookies,
        )

        # publish成功後は結果保存のSQLもcommitも行わない。
        assert commit_spy.await_count == observed["commit_count"]
        assert execute_spy.await_count == observed["execute_count"]

    assert response.status_code == 202, response.text
    assert response.json() == {
        "message": "再計算タスクを受け付けました",
        "task_id": observed["task_record_id"],
        "celery_task_id": observed["celery_task_id"],
        "status": "ACCEPTED",
    }
    UUID(str(observed["celery_task_id"]))
    row = await _task_for_project(async_db_session, project_id)
    assert str(row.id) == observed["task_record_id"]
    assert row.status == TaskStatus.PENDING
    assert row.result["celery_task_id"] == observed["celery_task_id"]
    celery_task.apply_async.assert_called_once_with(
        args=(str(project_id),),
        kwargs={"task_record_id": str(row.id)},
        task_id=observed["celery_task_id"],
    )


async def test_publish_failure_marks_only_pending_task_failed_and_never_runs_inline(
    client,
    async_db_session,
    test_organization,
    test_user,
    auth_cookies,
):
    project = await _create_project(
        async_db_session,
        test_organization.id,
        test_user.id,
    )

    with (
        patch(
            "src.services.snapshot_service.SnapshotService.build_project_data",
            new=AsyncMock(return_value={"floors": [], "schema_version": 2}),
        ),
        patch("src.tasks.calculation_tasks.calculate_project_geometries") as celery_task,
    ):
        celery_task.apply_async.side_effect = RuntimeError("broker unavailable")
        response = await client.post(
            f"/api/projects/{project.id}/calculation/recalc",
            cookies=auth_cookies,
        )

    assert response.status_code == 503, response.text
    row = await _task_for_project(async_db_session, project.id)
    assert row.status == TaskStatus.FAILED
    assert row.error == "broker unavailable"
    assert row.result["error_code"] == "E_TASK_DISPATCH"
    assert row.result["celery_task_id"] == celery_task.apply_async.call_args.kwargs["task_id"]
    celery_task.delay.assert_not_called()
    celery_task.run.assert_not_called()


@pytest.mark.parametrize("worker_status", [TaskStatus.RUNNING, TaskStatus.COMPLETED])
async def test_publish_response_loss_returns_same_ids_when_worker_already_claimed(
    worker_status,
    client,
    async_db_session,
    async_db_engine,
    test_organization,
    test_user,
    auth_cookies,
):
    project = await _create_project(
        async_db_session,
        test_organization.id,
        test_user.id,
    )
    dsn = _sync_dsn(async_db_engine)
    published: dict[str, str] = {}

    def publish_then_lose_response(*, args, kwargs, task_id):
        published["task_id"] = kwargs["task_record_id"]
        published["celery_task_id"] = task_id
        _finish_task_before_publish_response(
            dsn,
            kwargs["task_record_id"],
            worker_status,
        )
        raise RuntimeError("publish response lost")

    with (
        patch(
            "src.services.snapshot_service.SnapshotService.build_project_data",
            new=AsyncMock(return_value={"floors": [], "schema_version": 2}),
        ),
        patch("src.tasks.calculation_tasks.calculate_project_geometries") as celery_task,
    ):
        celery_task.apply_async.side_effect = publish_then_lose_response
        response = await client.post(
            f"/api/projects/{project.id}/calculation/recalc",
            cookies=auth_cookies,
        )

    assert response.status_code == 202, response.text
    assert response.json() == {
        "message": "再計算タスクをバックグラウンドで開始しました",
        "task_id": published["task_id"],
        "celery_task_id": published["celery_task_id"],
        "status": worker_status.value,
    }
    row = await _task_for_project(async_db_session, project.id)
    assert row.status == worker_status


@pytest.mark.parametrize("terminal_state", [TaskStatus.FAILED, None])
async def test_publish_failure_returns_503_for_other_or_unavailable_state(
    terminal_state,
    client,
    async_db_session,
    async_db_engine,
    test_organization,
    test_user,
    auth_cookies,
):
    project = await _create_project(
        async_db_session,
        test_organization.id,
        test_user.id,
    )
    dsn = _sync_dsn(async_db_engine)

    def publish_then_change_state(*, args, kwargs, task_id):
        if terminal_state is None:
            with psycopg2.connect(dsn) as conn, conn.cursor() as cursor:
                cursor.execute(
                    "DELETE FROM background_tasks WHERE id = %s",
                    (kwargs["task_record_id"],),
                )
        else:
            _finish_task_before_publish_response(
                dsn,
                kwargs["task_record_id"],
                terminal_state,
            )
        raise RuntimeError("publish response lost")

    with (
        patch(
            "src.services.snapshot_service.SnapshotService.build_project_data",
            new=AsyncMock(return_value={"floors": [], "schema_version": 2}),
        ),
        patch("src.tasks.calculation_tasks.calculate_project_geometries") as celery_task,
    ):
        celery_task.apply_async.side_effect = publish_then_change_state
        response = await client.post(
            f"/api/projects/{project.id}/calculation/recalc",
            cookies=auth_cookies,
        )

    assert response.status_code == 503, response.text


async def test_snapshot_write_failure_rolls_back_before_dispatch(
    client,
    async_db_session,
    test_organization,
    test_user,
    auth_cookies,
):
    project = await _create_project(
        async_db_session,
        test_organization.id,
        test_user.id,
    )
    project_id = project.id
    real_commit = async_db_session.commit
    real_rollback = async_db_session.rollback
    commit_calls = 0

    async def fail_snapshot_commit():
        nonlocal commit_calls
        commit_calls += 1
        if commit_calls == 2:
            raise RuntimeError("snapshot write failed")
        await real_commit()

    commit_mock = AsyncMock(side_effect=fail_snapshot_commit)
    rollback_spy = AsyncMock(wraps=real_rollback)

    with (
        patch.object(async_db_session, "commit", commit_mock),
        patch.object(async_db_session, "rollback", rollback_spy),
        patch(
            "src.services.snapshot_service.SnapshotService.build_project_data",
            new=AsyncMock(return_value={"floors": [], "schema_version": 2}),
        ),
        patch("src.tasks.calculation_tasks.calculate_project_geometries") as celery_task,
    ):
        response = await client.post(
            f"/api/projects/{project_id}/calculation/recalc",
            cookies=auth_cookies,
        )

    assert response.status_code == 202, response.text
    rollback_spy.assert_awaited_once()
    celery_task.apply_async.assert_called_once()
    snapshot_count = (await async_db_session.execute(
        select(func.count()).select_from(Snapshot).where(Snapshot.project_id == project_id)
    )).scalar_one()
    assert snapshot_count == 0


@pytest.mark.parametrize("active_status", [TaskStatus.PENDING, TaskStatus.RUNNING])
async def test_sequential_recalc_reuses_active_task_without_snapshot_or_publish(
    active_status,
    client,
    async_db_session,
    test_organization,
    test_user,
    auth_cookies,
):
    project = await _create_project(
        async_db_session,
        test_organization.id,
        test_user.id,
    )
    snapshot_builder = AsyncMock(return_value={"floors": [], "schema_version": 2})

    with (
        patch(
            "src.services.snapshot_service.SnapshotService.build_project_data",
            new=snapshot_builder,
        ),
        patch("src.tasks.calculation_tasks.calculate_project_geometries") as celery_task,
    ):
        first = await client.post(
            f"/api/projects/{project.id}/calculation/recalc",
            cookies=auth_cookies,
        )
        assert first.status_code == 202, first.text
        active_age = (
            timedelta(hours=1)
            if active_status == TaskStatus.RUNNING
            else timedelta(minutes=14)
        )
        await async_db_session.execute(
            update(BackgroundTask)
            .where(BackgroundTask.id == UUID(first.json()["task_id"]))
            .values(
                status=active_status,
                created_at=datetime.now(timezone.utc) - active_age,
            )
        )
        await async_db_session.commit()

        second = await client.post(
            f"/api/projects/{project.id}/calculation/recalc",
            cookies=auth_cookies,
        )

    assert second.status_code == 202, second.text
    assert second.json()["task_id"] == first.json()["task_id"]
    assert second.json()["celery_task_id"] == first.json()["celery_task_id"]
    celery_task.apply_async.assert_called_once()
    snapshot_builder.assert_awaited_once()
    rows = await _tasks_for_project(
        async_db_session,
        test_organization.id,
        project.id,
    )
    assert len(rows) == 1
    assert rows[0].status == active_status


async def test_expired_pending_dispatch_is_failed_then_replaced_and_published(
    client,
    async_db_session,
    test_organization,
    test_user,
    auth_cookies,
):
    project = await _create_project(
        async_db_session,
        test_organization.id,
        test_user.id,
    )
    expired = BackgroundTask(
        id=uuid4(),
        organization_id=test_organization.id,
        name=f"Calculate Quantities for Project {project.id}",
        status=TaskStatus.PENDING,
        result={"progress": 0, "celery_task_id": "uncertain-old-publish"},
        created_at=datetime.now(timezone.utc) - timedelta(minutes=16),
    )
    async_db_session.add(expired)
    await async_db_session.commit()

    with (
        patch(
            "src.services.snapshot_service.SnapshotService.build_project_data",
            new=AsyncMock(return_value={"floors": [], "schema_version": 2}),
        ),
        patch("src.tasks.calculation_tasks.calculate_project_geometries") as celery_task,
    ):
        response = await client.post(
            f"/api/projects/{project.id}/calculation/recalc",
            cookies=auth_cookies,
        )

    assert response.status_code == 202, response.text
    assert response.json()["task_id"] != str(expired.id)
    celery_task.apply_async.assert_called_once()
    rows = await _tasks_for_project(
        async_db_session,
        test_organization.id,
        project.id,
    )
    by_id = {row.id: row for row in rows}
    assert len(rows) == 2
    assert by_id[expired.id].status == TaskStatus.FAILED
    assert by_id[expired.id].result["error_code"] == "E_TASK_DISPATCH_STALE"
    assert by_id[expired.id].result["celery_task_id"] == "uncertain-old-publish"
    replacement = by_id[UUID(response.json()["task_id"])]
    assert replacement.status == TaskStatus.PENDING


async def test_expired_pending_claim_race_reloads_running_after_serialization(
    async_db_engine,
    async_db_session,
    async_session_factory,
    test_organization,
):
    from src.api.calculation import (
        _find_active_calculation_task,
        _reusable_active_calculation_task,
    )

    task_name = f"Calculate Quantities for Project {uuid4()}"
    expired = BackgroundTask(
        id=uuid4(),
        organization_id=test_organization.id,
        name=task_name,
        status=TaskStatus.PENDING,
        result={"celery_task_id": "worker-will-claim"},
        created_at=datetime.now(timezone.utc) - timedelta(minutes=16),
    )
    async_db_session.add(expired)
    await async_db_session.commit()

    first_lookup = True

    async def find_then_worker_claim(db, *, organization_id, task_name):
        nonlocal first_lookup
        row = await _find_active_calculation_task(
            db,
            organization_id=organization_id,
            task_name=task_name,
        )
        if first_lookup:
            first_lookup = False
            async with async_session_factory() as worker_db:
                await worker_db.execute(
                    update(BackgroundTask)
                    .where(BackgroundTask.id == expired.id)
                    .where(BackgroundTask.status == TaskStatus.PENDING)
                    .values(status=TaskStatus.RUNNING)
                )
                await worker_db.commit()
        return row

    rr_engine = create_async_engine(
        async_db_engine.url.render_as_string(hide_password=False),
        execution_options={"isolation_level": "REPEATABLE READ"},
    )
    rr_session_factory = async_sessionmaker(rr_engine, expire_on_commit=False)
    try:
        async with rr_session_factory() as rr_db:
            rollback_spy = AsyncMock(wraps=rr_db.rollback)
            with (
                patch.object(rr_db, "rollback", rollback_spy),
                patch(
                    "src.api.calculation._find_active_calculation_task",
                    side_effect=find_then_worker_claim,
                ),
            ):
                reusable = await _reusable_active_calculation_task(
                    rr_db,
                    organization_id=test_organization.id,
                    task_name=task_name,
                )
    finally:
        await rr_engine.dispose()

    assert reusable is not None
    assert reusable.id == expired.id
    assert reusable.status == TaskStatus.RUNNING
    rollback_spy.assert_awaited_once()


@pytest.mark.parametrize("terminal_status", [TaskStatus.COMPLETED, TaskStatus.FAILED])
async def test_terminal_task_allows_a_new_recalculation(
    terminal_status,
    client,
    async_db_session,
    test_organization,
    test_user,
    auth_cookies,
):
    project = await _create_project(
        async_db_session,
        test_organization.id,
        test_user.id,
    )

    with (
        patch(
            "src.services.snapshot_service.SnapshotService.build_project_data",
            new=AsyncMock(return_value={"floors": [], "schema_version": 2}),
        ),
        patch("src.tasks.calculation_tasks.calculate_project_geometries") as celery_task,
    ):
        first = await client.post(
            f"/api/projects/{project.id}/calculation/recalc",
            cookies=auth_cookies,
        )
        assert first.status_code == 202, first.text
        await async_db_session.execute(
            update(BackgroundTask)
            .where(BackgroundTask.id == UUID(first.json()["task_id"]))
            .values(status=terminal_status)
        )
        await async_db_session.commit()

        second = await client.post(
            f"/api/projects/{project.id}/calculation/recalc",
            cookies=auth_cookies,
        )

    assert second.status_code == 202, second.text
    assert second.json()["task_id"] != first.json()["task_id"]
    assert second.json()["celery_task_id"] != first.json()["celery_task_id"]
    assert celery_task.apply_async.call_count == 2
    rows = await _tasks_for_project(
        async_db_session,
        test_organization.id,
        project.id,
    )
    assert [row.status for row in rows].count(TaskStatus.PENDING) == 1
    assert [row.status for row in rows].count(terminal_status) == 1


async def test_same_task_name_in_other_organization_does_not_block_recalculation(
    client,
    async_db_session,
    test_organization,
    other_organization,
    test_user,
    auth_cookies,
):
    project = await _create_project(
        async_db_session,
        test_organization.id,
        test_user.id,
    )
    other_task = BackgroundTask(
        id=uuid4(),
        organization_id=other_organization.id,
        name=f"Calculate Quantities for Project {project.id}",
        status=TaskStatus.PENDING,
        result={"celery_task_id": "other-org-celery"},
    )
    async_db_session.add(other_task)
    await async_db_session.commit()

    with (
        patch(
            "src.services.snapshot_service.SnapshotService.build_project_data",
            new=AsyncMock(return_value={"floors": [], "schema_version": 2}),
        ),
        patch("src.tasks.calculation_tasks.calculate_project_geometries") as celery_task,
    ):
        response = await client.post(
            f"/api/projects/{project.id}/calculation/recalc",
            cookies=auth_cookies,
        )

    assert response.status_code == 202, response.text
    assert response.json()["task_id"] != str(other_task.id)
    assert response.json()["celery_task_id"] != "other-org-celery"
    celery_task.apply_async.assert_called_once()
    own_rows = await _tasks_for_project(
        async_db_session,
        test_organization.id,
        project.id,
    )
    other_rows = await _tasks_for_project(
        async_db_session,
        other_organization.id,
        project.id,
    )
    assert len(own_rows) == len(other_rows) == 1


async def test_legacy_spatial_start_reuses_canonical_active_task(
    client,
    async_db_session,
    test_organization,
    test_user,
    auth_cookies,
):
    project = await _create_project(
        async_db_session,
        test_organization.id,
        test_user.id,
    )
    snapshot_builder = AsyncMock(return_value={"floors": [], "schema_version": 2})

    with (
        patch(
            "src.services.snapshot_service.SnapshotService.build_project_data",
            new=snapshot_builder,
        ),
        patch("src.tasks.calculation_tasks.calculate_project_geometries") as celery_task,
    ):
        canonical = await client.post(
            f"/api/projects/{project.id}/calculation/recalc",
            cookies=auth_cookies,
        )
        legacy = await client.post(
            "/api/spatial-calc/calculate/quantities",
            params={"project_id": str(project.id)},
            cookies=auth_cookies,
        )

    assert canonical.status_code == legacy.status_code == 202
    assert canonical.json()["task_id"] == legacy.json()["task_id"]
    assert canonical.json()["celery_task_id"] == legacy.json()["celery_task_id"]
    celery_task.apply_async.assert_called_once()
    snapshot_builder.assert_awaited_once()


async def test_parallel_recalc_requests_share_one_db_claim_and_one_publish(
    async_db_session,
    async_session_factory,
    test_organization,
    test_user,
    auth_cookies,
):
    """precheckを同時に通ってもpartial unique indexのloserは既存taskへ合流する。"""
    from src.api.calculation import _find_active_calculation_task

    project = await _create_project(
        async_db_session,
        test_organization.id,
        test_user.id,
    )
    both_prechecks_finished = asyncio.Event()
    initial_checks = 0

    async def synchronize_initial_prechecks(db, *, organization_id, task_name):
        nonlocal initial_checks
        row = await _find_active_calculation_task(
            db,
            organization_id=organization_id,
            task_name=task_name,
        )
        if row is None and initial_checks < 2:
            initial_checks += 1
            if initial_checks == 2:
                both_prechecks_finished.set()
            await asyncio.wait_for(both_prechecks_finished.wait(), timeout=2)
        return row

    async def independent_db():
        async with async_session_factory() as db:
            yield db

    previous_override = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = independent_db
    snapshot_builder = AsyncMock(return_value={"floors": [], "schema_version": 2})
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
        ) as concurrent_client:
            with (
                patch(
                    "src.api.calculation._find_active_calculation_task",
                    side_effect=synchronize_initial_prechecks,
                ),
                patch(
                    "src.services.snapshot_service.SnapshotService.build_project_data",
                    new=snapshot_builder,
                ),
                patch(
                    "src.tasks.calculation_tasks.calculate_project_geometries",
                ) as celery_task,
            ):
                first, second = await asyncio.gather(
                    concurrent_client.post(
                        f"/api/projects/{project.id}/calculation/recalc",
                        cookies=auth_cookies,
                    ),
                    concurrent_client.post(
                        f"/api/projects/{project.id}/calculation/recalc",
                        cookies=auth_cookies,
                    ),
                )
    finally:
        if previous_override is None:
            app.dependency_overrides.pop(get_db, None)
        else:
            app.dependency_overrides[get_db] = previous_override

    assert first.status_code == second.status_code == 202
    assert first.json()["task_id"] == second.json()["task_id"]
    assert first.json()["celery_task_id"] == second.json()["celery_task_id"]
    celery_task.apply_async.assert_called_once()
    snapshot_builder.assert_awaited_once()
    rows = await _tasks_for_project(
        async_db_session,
        test_organization.id,
        project.id,
    )
    active = [
        row for row in rows
        if row.status in (TaskStatus.PENDING, TaskStatus.RUNNING)
    ]
    assert len(active) == 1
