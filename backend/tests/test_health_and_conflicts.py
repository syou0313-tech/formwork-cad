"""生存確認と DB 競合の翻訳（2026-11-05 接続枯渇の修正）"""
import asyncio
import time
from unittest.mock import patch
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from src.api import health
from src.core.error_handlers import is_concurrent_db_error
from src.db.models import Drawing, Project
from src.main import app
from src.services.operation_log_service import log_operations


class _Original(Exception):
    def __init__(self, sqlstate):
        super().__init__("秘密の内部文言")
        self.sqlstate = sqlstate


def _db_error(sqlstate):
    return DBAPIError("UPDATE", {}, _Original(sqlstate), False)


@pytest.fixture
async def bare_client():
    # 例外を試験へ送り返さず、利用者が受け取る応答を確かめる
    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test",
    ) as ac:
        yield ac


def test_api_engine_limits():
    """上限を増やして漏れを隠さない。時間制限の値は db/session.py の実測に基づく"""
    from src.db import session
    assert (session.POOL_SIZE, session.MAX_OVERFLOW) == (5, 10)
    assert session.engine.pool.timeout() == 10
    assert session.engine.pool._pre_ping is True


async def test_background_session_settings_are_really_applied():
    """分離レベルと時間制限は接続で実際に確かめる（engine.execution_options では効かなかった）"""
    from sqlalchemy import text

    from src.db import session
    try:
        async with session.background_session_maker() as db:
            shown = [
                (await db.execute(text(f"SHOW {name}"))).scalar_one()
                for name in ("transaction_isolation", "statement_timeout", "lock_timeout",
                             "idle_in_transaction_session_timeout")
            ]
    finally:
        await session.background_engine.dispose()
    assert shown == ["read committed", "1min", "15s", "5min"]


class TestHealth:
    async def test_healthy(self, bare_client):
        async def ok():
            return None
        with patch.object(health, "_ping", ok):
            response = await bare_client.get("/api/health")
        assert response.status_code == 200
        assert response.json() == {"status": "healthy", "db": "connected"}

    async def test_failure_returns_503_without_exception_text(self, bare_client):
        async def broken():
            raise RuntimeError("password=secret host=db")
        with patch.object(health, "_ping", broken):
            response = await bare_client.get("/api/health")
        assert response.status_code == 503
        assert response.json() == {"status": "unhealthy", "db": "disconnected"}
        assert "secret" not in response.text

    async def test_exhausted_pool_answers_503_within_three_seconds(self, bare_client):
        async def stuck():
            await asyncio.sleep(30)
        with (
            patch.object(health, "_ping", stuck),
            patch.object(health.engine.pool, "checkedout", lambda: health.POOL_SIZE + health.MAX_OVERFLOW),
        ):
            started = time.monotonic()
            response = await bare_client.get("/api/health")
        assert time.monotonic() - started < 3
        assert response.status_code == 503
        assert response.json()["db"] == "pool_exhausted"


class TestConcurrentErrorClassification:
    @pytest.mark.parametrize("sqlstate", ["40001", "40P01", "55P03"])
    def test_concurrent(self, sqlstate):
        assert is_concurrent_db_error(_db_error(sqlstate))

    def test_other_errors_are_not_concurrent(self):
        assert not is_concurrent_db_error(_db_error("23505"))
        assert not is_concurrent_db_error(RuntimeError("x"))


class TestTranslation:
    @pytest.fixture
    async def drawing(self, async_db_session, test_organization, test_user, tmp_path):
        original = tmp_path / "原本.pdf"
        original.write_bytes(b"%PDF-1.4 synthetic")
        project = Project(id=uuid4(), name="図面削除", organization_id=test_organization.id,
                          created_by=test_user.id)
        async_db_session.add(project)
        await async_db_session.flush()
        drawing = Drawing(id=uuid4(), project_id=project.id, filename="原本.pdf",
                          mime="application/pdf", size_bytes=18, page_count=1, path=str(original))
        async_db_session.add(drawing)
        await async_db_session.commit()
        return project, drawing, original

    async def _client(self, async_db_session):
        from src.api.deps import get_db

        async def override():
            yield async_db_session
        app.dependency_overrides[get_db] = override
        return AsyncClient(
            transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test",
        )

    async def test_drawing_delete_conflict_is_409_and_restores_file(
        self, async_db_session, auth_cookies, drawing,
    ):
        project, record, original = drawing
        real_commit = async_db_session.commit

        async def conflicted():
            raise _db_error("40001")
        ac = await self._client(async_db_session)
        try:
            async with ac:
                with patch.object(async_db_session, "commit", conflicted):
                    response = await ac.delete(
                        f"/api/projects/{project.id}/drawings/{record.id}", cookies=auth_cookies,
                    )
        finally:
            app.dependency_overrides.clear()
        assert response.status_code == 409, response.text
        assert response.json()["error"]["code"] == "CONFLICT"
        assert "秘密" not in response.text
        assert original.read_bytes() == b"%PDF-1.4 synthetic", "退避した原本が元の場所へ戻ること"
        await real_commit()

    async def test_other_db_error_stays_500_with_generic_message(
        self, async_db_session, auth_cookies, drawing,
    ):
        project, record, _ = drawing

        async def broken():
            raise _db_error("23505")
        ac = await self._client(async_db_session)
        try:
            async with ac:
                with patch.object(async_db_session, "commit", broken):
                    response = await ac.delete(
                        f"/api/projects/{project.id}/drawings/{record.id}", cookies=auth_cookies,
                    )
        finally:
            app.dependency_overrides.clear()
        assert response.status_code == 500
        assert response.json()["error"]["message"] == "内部エラーが発生しました"
        assert "秘密" not in response.text

    async def test_statement_timeout_is_503(self, async_db_session, auth_cookies, drawing):
        project, _, _ = drawing

        async def canceled(*_args, **_kwargs):
            raise _db_error("57014")
        ac = await self._client(async_db_session)
        try:
            async with ac:
                with patch.object(async_db_session, "execute", canceled):
                    response = await ac.get(
                        f"/api/projects/{project.id}/drawings", cookies=auth_cookies,
                    )
        finally:
            app.dependency_overrides.clear()
        assert response.status_code == 503
        assert "秘密" not in response.text

    async def test_pool_timeout_is_503_with_retry_after(self, async_db_session, auth_cookies, drawing):
        project, record, _ = drawing

        async def timed_out(*_args, **_kwargs):
            raise PoolTimeoutError("QueuePool limit of size 5 overflow 10 reached")
        ac = await self._client(async_db_session)
        try:
            async with ac:
                with patch.object(async_db_session, "execute", timed_out):
                    response = await ac.get(
                        f"/api/projects/{project.id}/drawings", cookies=auth_cookies,
                    )
        finally:
            app.dependency_overrides.clear()
        assert response.status_code == 503
        assert response.headers["retry-after"] == "10"
        assert "QueuePool" not in response.text

    async def test_log_operations_passes_conflict_through(self, async_db_session):
        async def conflicted(*_args, **_kwargs):
            raise _db_error("40001")
        with patch.object(async_db_session, "commit", conflicted):
            with pytest.raises(DBAPIError):
                await log_operations(async_db_session, [])

    async def test_log_operations_general_failure_stays_500(self, async_db_session):
        from fastapi import HTTPException

        async def broken(*_args, **_kwargs):
            raise RuntimeError("記録先が壊れた")
        with patch.object(async_db_session, "commit", broken):
            with pytest.raises(HTTPException) as caught:
                await log_operations(async_db_session, [])
        assert caught.value.status_code == 500
