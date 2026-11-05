"""進捗の配信は長い間 API の接続を持たない（2026-11-05 接続枯渇の修正）"""
import json
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from starlette.requests import Request

from src.api import calculation_stream
from src.db.models import BackgroundTask, Project, TaskStatus


def _disconnected_request(checks_until_disconnect=None):
    state = {"n": 0}

    async def receive():
        state["n"] += 1
        if checks_until_disconnect is not None and state["n"] > checks_until_disconnect:
            return {"type": "http.disconnect"}
        return {"type": "http.request", "body": b"", "more_body": True}

    return Request({"type": "http", "method": "GET", "headers": [], "path": "/"}, receive)


@pytest.fixture
async def stream_engine(async_db_engine, monkeypatch):
    engine = create_async_engine(async_db_engine.url, pool_size=1, max_overflow=0, pool_timeout=2)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr(calculation_stream, "async_session_maker", factory)
    yield engine
    await engine.dispose()


async def _project_and_task(db, organization, user, status):
    project = Project(id=uuid4(), name="進捗", organization_id=organization.id, created_by=user.id)
    task = BackgroundTask(
        id=uuid4(), organization_id=organization.id,
        name=f"Calculate Quantities for Project {project.id}",
        status=status, result={"progress": 40, "message": "計算中"},
    )
    db.add_all([project, task])
    await db.commit()
    return project, task


async def _start(db, organization, user, project, request):
    response = await calculation_stream.stream_calculation(
        request, project.id, db=db, current_user=user, org_id=organization.id,
    )
    return response.body_iterator


async def test_completed_stream_returns_connection(
    async_db_session, test_organization, test_user, stream_engine,
):
    project, _ = await _project_and_task(
        async_db_session, test_organization, test_user, TaskStatus.COMPLETED,
    )
    events = await _start(
        async_db_session, test_organization, test_user, project, _disconnected_request(),
    )
    received = [event async for event in events]
    assert [e["event"] for e in received] == ["complete"]
    assert json.loads(received[0]["data"])["status"] == "COMPLETED"
    assert stream_engine.pool.checkedout() == 0


async def test_connection_is_not_held_between_events_and_status_changes_are_read(
    async_db_session, test_organization, test_user, stream_engine,
):
    """配信の途中（イベントを渡した時点）で接続を持っていない。別接続の状態変化も読める"""
    project, task = await _project_and_task(
        async_db_session, test_organization, test_user, TaskStatus.RUNNING,
    )
    events = await _start(
        async_db_session, test_organization, test_user, project, _disconnected_request(),
    )
    first = await events.__anext__()
    assert first["event"] == "progress"
    assert json.loads(first["data"])["percent"] == 40
    assert stream_engine.pool.checkedout() == 0

    task.status = TaskStatus.FAILED
    task.error = "計算に失敗しました"
    await async_db_session.commit()

    second = await events.__anext__()
    assert second["event"] == "error"
    assert json.loads(second["data"])["error"] == "計算に失敗しました"
    with pytest.raises(StopAsyncIteration):
        await events.__anext__()
    assert stream_engine.pool.checkedout() == 0


async def test_disconnect_ends_stream_without_holding_connection(
    async_db_session, test_organization, test_user, stream_engine,
):
    project, _ = await _project_and_task(
        async_db_session, test_organization, test_user, TaskStatus.RUNNING,
    )
    events = await _start(
        async_db_session, test_organization, test_user, project, _disconnected_request(0),
    )
    received = [event async for event in events]
    assert received == []
    assert stream_engine.pool.checkedout() == 0
