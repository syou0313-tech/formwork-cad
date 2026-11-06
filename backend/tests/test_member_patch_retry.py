"""部材の PATCH の同時実行（2026-11-05 編集の安定化 B-4）

本番と同じ REPEATABLE READ の実接続で、要求ごとに別のセッションを使う。
B-1 の反証で「4 並列・別の部材へ 348 PUT で 409 が 231」と測られた競合を、利用者に見せない。
再試行は毎回新しい読み取り時点で expected を照合し直すので、他の人の値を黙って上書きしない。
"""
import asyncio
from unittest.mock import patch
from uuid import uuid4

import pytest
import pytest_asyncio
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.api.deps import get_db
from src.api import members as members_api
from src.db.models import Floor, Member, OperationLog, Project
from src.main import app
from src.services.operation_log_service import log_operations as real_log_operations


class SerializationFailure(Exception):
    sqlstate = "40001"


def _serialization_error():
    return DBAPIError("UPDATE projects", {}, SerializationFailure(), False)


@pytest_asyncio.fixture
async def rr_client(async_db_engine):
    """要求ごとに別のセッション（本番の get_db と同じ形）で動く HTTP クライアント"""
    engine = create_async_engine(
        async_db_engine.url.render_as_string(hide_password=False),
        pool_size=12,
        execution_options={"isolation_level": "REPEATABLE READ"},
    )
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db():
        async with maker() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    try:
        with patch("src.api.members.schedule_geometry_refresh"):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                client.test_engine = engine
                yield client
    finally:
        app.dependency_overrides.pop(get_db, None)
        await engine.dispose()


async def _seed(db, org, user, count=6):
    project = Project(id=uuid4(), name="同時編集", organization_id=org.id, created_by=user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    members = [
        Member(id=uuid4(), floor_id=floor.id, type="COL", name=f"C{i}", width=0.6, depth=0.6, height=3.0,
               pos_x=float(i * 10), pos_y=0.0, pos_z=1.5, formwork_area=7.2, concrete_volume=1.08)
        for i in range(count)
    ]
    db.add_all([project, floor, *members])
    await db.commit()
    return project.id, floor.id, [m.id for m in members]


async def _row(db, member_id):
    db.expire_all()
    row = (await db.execute(text(
        "SELECT width, height, name FROM members WHERE id = :id"), {"id": member_id})).one()
    await db.commit()
    return row


async def _exists(db, member_id):
    db.expire_all()
    found = (await db.execute(text("SELECT 1 FROM members WHERE id = :id"), {"id": member_id})).first()
    await db.commit()
    return found is not None


async def _logs(db, member_id):
    db.expire_all()
    rows = (await db.execute(select(OperationLog).where(OperationLog.target_id == member_id))).scalars().all()
    await db.commit()
    return rows


class TestParallelEdits:
    async def test_six_different_members_all_succeed(
        self, rr_client, auth_cookies, async_db_session, test_organization, test_user,
    ):
        project_id, _, ids = await _seed(async_db_session, test_organization, test_user)
        responses = await asyncio.gather(*[
            rr_client.patch(f"/api/members/{member_id}", cookies=auth_cookies,
                            json={"changes": {"width": 0.8}, "expected": {"width": 0.6}})
            for member_id in ids
        ])
        assert [r.status_code for r in responses] == [200] * 6, [r.text for r in responses]
        for member_id in ids:
            assert (await _row(async_db_session, member_id)).width == 0.8
            assert len(await _logs(async_db_session, member_id)) == 1
        stale = (await async_db_session.execute(
            select(Project.calculation_stale_at).where(Project.id == project_id))).scalar_one()
        assert stale is not None

    async def test_same_member_different_fields_both_remain(
        self, rr_client, auth_cookies, async_db_session, test_organization, test_user,
    ):
        _, _, ids = await _seed(async_db_session, test_organization, test_user, count=1)
        member_id = ids[0]
        first, second = await asyncio.gather(
            rr_client.patch(f"/api/members/{member_id}", cookies=auth_cookies,
                            json={"changes": {"width": 0.8}, "expected": {"width": 0.6}}),
            rr_client.patch(f"/api/members/{member_id}", cookies=auth_cookies,
                            json={"changes": {"height": 3.6}, "expected": {"height": 3.0}}),
        )
        assert (first.status_code, second.status_code) == (200, 200), first.text + second.text
        row = await _row(async_db_session, member_id)
        assert (row.width, row.height) == (0.8, 3.6)

    async def test_same_field_one_wins_and_the_other_sees_a_conflict(
        self, rr_client, auth_cookies, async_db_session, test_organization, test_user,
    ):
        _, _, ids = await _seed(async_db_session, test_organization, test_user, count=1)
        member_id = ids[0]
        first, second = await asyncio.gather(
            rr_client.patch(f"/api/members/{member_id}", cookies=auth_cookies,
                            json={"changes": {"width": 0.8}, "expected": {"width": 0.6}}),
            rr_client.patch(f"/api/members/{member_id}", cookies=auth_cookies,
                            json={"changes": {"width": 0.9}, "expected": {"width": 0.6}}),
        )
        assert sorted([first.status_code, second.status_code]) == [200, 409], first.text + second.text
        winner, loser = (first, second) if first.status_code == 200 else (second, first)
        assert loser.json()["error"]["code"] == "MEMBER_CHANGE_CONFLICT"
        conflict = loser.json()["error"]["details"]["conflicts"][0]
        assert conflict["current"] == winner.json()["width"]
        assert (await _row(async_db_session, member_id)).width == winner.json()["width"]
        assert len(await _logs(async_db_session, member_id)) == 1


class TestWaitingForTheProjectTurn:
    async def test_waiting_requests_do_not_hold_connections(
        self, rr_client, auth_cookies, async_db_session, test_organization, test_user,
    ):
        """順番待ちの間に接続を持つと、1 人の貼り付けで接続の上限に達する"""
        project_id, _, ids = await _seed(async_db_session, test_organization, test_user)
        lock = members_api._project_write_lock(project_id)
        await lock.acquire()
        tasks = [asyncio.create_task(rr_client.patch(
            f"/api/members/{member_id}", cookies=auth_cookies,
            json={"changes": {"width": 0.8}, "expected": {"width": 0.6}},
        )) for member_id in ids]
        try:
            for _ in range(200):
                await asyncio.sleep(0.01)
                if len(lock._waiters or ()) == len(ids):
                    break
            waiting = len(lock._waiters or ())
            connections_held = rr_client.test_engine.pool.checkedout()
        finally:
            # 判定の前に必ず放して完了させる（残すと後始末の DROP TABLE が待ち続ける）
            lock.release()
            responses = await asyncio.gather(*tasks)
        assert waiting == len(ids)
        assert connections_held == 0
        assert [r.status_code for r in responses] == [200] * 6


class TestRetry:
    @pytest.fixture
    def no_wait(self, monkeypatch):
        monkeypatch.setattr(members_api, "_RETRY_DELAYS", (0.0, 0.0, 0.0))

    async def test_one_injected_failure_is_retried_and_logged_once(
        self, rr_client, auth_cookies, async_db_session, test_organization, test_user, no_wait,
    ):
        _, _, ids = await _seed(async_db_session, test_organization, test_user, count=1)
        calls = []

        async def flaky(db, entries):
            calls.append(len(entries))
            if len(calls) == 1:
                raise _serialization_error()
            await real_log_operations(db, entries)

        with patch("src.api.members.log_operations", side_effect=flaky):
            response = await rr_client.patch(f"/api/members/{ids[0]}", cookies=auth_cookies,
                                             json={"changes": {"width": 0.8}, "expected": {"width": 0.6}})
        assert response.status_code == 200, response.text
        assert calls == [1, 1]
        assert (await _row(async_db_session, ids[0])).width == 0.8
        assert len(await _logs(async_db_session, ids[0])) == 1

    async def test_delete_is_retried_and_logged_once(
        self, rr_client, auth_cookies, async_db_session, test_organization, test_user, no_wait,
    ):
        # 編集の直後の削除は裏の形状更新と重なる。利用者の失敗にしない
        _, _, ids = await _seed(async_db_session, test_organization, test_user, count=2)
        calls = []

        async def flaky(db, entries):
            calls.append(len(entries))
            if len(calls) == 1:
                raise _serialization_error()
            await real_log_operations(db, entries)

        with patch("src.api.members.log_operations", side_effect=flaky):
            response = await rr_client.delete(f"/api/members/{ids[0]}", cookies=auth_cookies)
        assert response.status_code == 200, response.text
        assert calls == [1, 1]
        assert await _exists(async_db_session, ids[0]) is False
        assert await _exists(async_db_session, ids[1]) is True
        assert len(await _logs(async_db_session, ids[0])) == 1

    async def test_delete_retry_exhausted_keeps_the_member_and_returns_409(
        self, rr_client, auth_cookies, async_db_session, test_organization, test_user, no_wait,
    ):
        _, _, ids = await _seed(async_db_session, test_organization, test_user, count=1)

        async def always(db, entries):
            raise _serialization_error()

        with patch("src.api.members.log_operations", side_effect=always):
            response = await rr_client.delete(f"/api/members/{ids[0]}", cookies=auth_cookies)
        assert response.status_code == 409, response.text
        assert await _exists(async_db_session, ids[0]) is True

    async def test_delete_of_locked_member_is_not_retried_and_stays(
        self, rr_client, auth_cookies, async_db_session, test_organization, test_user, no_wait,
    ):
        _, _, ids = await _seed(async_db_session, test_organization, test_user, count=1)
        lock = await rr_client.patch(f"/api/members/{ids[0]}", cookies=auth_cookies,
                                     json={"changes": {"is_locked": True}, "expected": {"is_locked": False}})
        assert lock.status_code == 200, lock.text
        response = await rr_client.delete(f"/api/members/{ids[0]}", cookies=auth_cookies)
        assert response.status_code == 409
        assert "ロック" in response.json()["error"]["message"]
        assert await _exists(async_db_session, ids[0]) is True

    async def test_failure_wrapped_in_http_exception_is_retried(
        self, rr_client, auth_cookies, async_db_session, test_organization, test_user, no_wait,
    ):
        _, _, ids = await _seed(async_db_session, test_organization, test_user, count=1)
        calls = []

        async def flaky(db, entries):
            calls.append(1)
            if len(calls) == 1:
                try:
                    raise _serialization_error()
                except DBAPIError as exc:
                    raise HTTPException(status_code=500, detail="記録できない") from exc
            await real_log_operations(db, entries)

        with patch("src.api.members.log_operations", side_effect=flaky):
            response = await rr_client.patch(f"/api/members/{ids[0]}", cookies=auth_cookies,
                                             json={"changes": {"width": 0.8}, "expected": {"width": 0.6}})
        assert response.status_code == 200, response.text
        assert len(calls) == 2

    async def test_exhausted_retries_return_the_existing_conflict_message(
        self, rr_client, auth_cookies, async_db_session, test_organization, test_user, no_wait,
    ):
        _, _, ids = await _seed(async_db_session, test_organization, test_user, count=1)
        calls = []

        async def always(db, entries):
            calls.append(1)
            raise _serialization_error()

        with patch("src.api.members.log_operations", side_effect=always):
            response = await rr_client.patch(f"/api/members/{ids[0]}", cookies=auth_cookies,
                                             json={"changes": {"width": 0.8}, "expected": {"width": 0.6}})
        assert response.status_code == 409
        body = response.json()["error"]
        assert body["code"] == "CONFLICT"
        assert "古い入力を自動で上書きしていません" in body["message"]
        assert len(calls) == 1 + len(members_api._RETRY_DELAYS)
        assert (await _row(async_db_session, ids[0])).width == 0.6
        assert await _logs(async_db_session, ids[0]) == []

    async def test_a_retry_checks_expected_again_against_the_new_value(
        self, rr_client, auth_cookies, async_db_session, async_session_factory, test_organization, test_user, no_wait,
    ):
        """1 回目の失敗の間に他の人が同じ項目を変えたら、再試行は上書きせず競合にする"""
        _, _, ids = await _seed(async_db_session, test_organization, test_user, count=1)
        calls = []

        async def someone_else_saves_first(db, entries):
            calls.append(1)
            # 1 回目の取引を閉じてから書く（行ロックを持ったまま待つと試験が止まる）
            await db.rollback()
            async with async_session_factory() as other:
                await other.execute(text("UPDATE members SET width = 0.7 WHERE id = :id"), {"id": ids[0]})
                await other.commit()
            raise _serialization_error()

        with patch("src.api.members.log_operations", side_effect=someone_else_saves_first):
            response = await rr_client.patch(f"/api/members/{ids[0]}", cookies=auth_cookies,
                                             json={"changes": {"width": 0.8}, "expected": {"width": 0.6}})
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "MEMBER_CHANGE_CONFLICT"
        assert len(calls) == 1
        assert (await _row(async_db_session, ids[0])).width == 0.7

    async def test_approval_at_the_same_time_keeps_the_member_unchanged(
        self, rr_client, auth_cookies, async_db_session, async_session_factory, test_organization, test_user, no_wait,
    ):
        project_id, _, ids = await _seed(async_db_session, test_organization, test_user, count=1)
        calls = []

        async def approved_before_commit(db, entries):
            calls.append(1)
            if len(calls) == 1:
                async with async_session_factory() as other:
                    await other.execute(
                        text("UPDATE projects SET settings = '{\"status\": \"approved\"}' WHERE id = :id"),
                        {"id": project_id})
                    await other.commit()
            await real_log_operations(db, entries)

        with patch("src.api.members.log_operations", side_effect=approved_before_commit):
            response = await rr_client.patch(f"/api/members/{ids[0]}", cookies=auth_cookies,
                                             json={"changes": {"width": 0.8}, "expected": {"width": 0.6}})
        assert response.status_code == 409
        assert "承認" in response.json()["error"]["message"]
        assert (await _row(async_db_session, ids[0])).width == 0.6
        assert await _logs(async_db_session, ids[0]) == []
