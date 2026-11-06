"""部材の一括 PATCH（2026-11-05 編集の安定化 B-4）: 全部か無か、記録は部材ごと、確定は 1 回。"""
import asyncio
from unittest.mock import patch
from uuid import uuid4

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from shapely import wkt as shapely_wkt
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.api.deps import get_db
from src.db.models import Floor, Member, OperationLog, Project
from src.main import app
from src.services.operation_log_service import log_operations as real_log_operations


async def _seed(db, org, user, count=6, **overrides):
    project = Project(id=uuid4(), name="一括", organization_id=org.id, created_by=user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    other_floor = Floor(id=uuid4(), project_id=project.id, name="2F", elevation=3.0)
    values = dict(type="GIR", width=0.3, depth=6.0, height=0.7, pos_y=0.0, pos_z=2.65)
    values.update(overrides)
    members = [Member(id=uuid4(), floor_id=floor.id, name="G1", pos_x=float(i * 10), **values) for i in range(count)]
    db.add_all([project, floor, other_floor, *members])
    await db.commit()
    return project.id, floor.id, other_floor.id, [m.id for m in members]


def _item(member_id, changes, expected):
    return {"member_id": str(member_id), "changes": changes, "expected": expected}


async def _widths(db, ids):
    db.expire_all()
    rows = (await db.execute(text(
        "SELECT id, width FROM members WHERE id = ANY(CAST(:ids AS uuid[]))"), {"ids": [str(i) for i in ids]})).all()
    await db.commit()
    return {row.id: row.width for row in rows}


async def _log_rows(db, ids):
    db.expire_all()
    rows = (await db.execute(select(OperationLog).where(OperationLog.target_id.in_(ids)))).scalars().all()
    await db.commit()
    return rows


class TestAllOrNothing:
    async def test_six_same_name_members_change_together_with_one_commit(
        self, client, auth_cookies, async_db_session, test_organization, test_user, monkeypatch,
    ):
        project_id, floor_id, _, ids = await _seed(async_db_session, test_organization, test_user)
        log_calls = []

        async def counting(db, entries):
            log_calls.append(len(entries))
            await real_log_operations(db, entries)

        scheduled = []
        monkeypatch.setattr("src.api.members.log_operations", counting)
        monkeypatch.setattr("src.api.members.schedule_geometry_refresh",
                            lambda tasks, pid, members: scheduled.append((pid, set(members))))
        response = await client.patch(f"/api/floors/{floor_id}/members/batch", cookies=auth_cookies, json={
            "items": [_item(i, {"width": 0.45}, {"width": 0.3}) for i in ids],
        })
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["updated_count"] == 6
        assert body["no_change_count"] == 0
        assert [m["width"] for m in body["members"]] == [0.45] * 6
        # 通常の応答と同じ形（input_status の指紋も入る）
        assert all(len(m["input_status"]["input_fingerprint"]) == 64 for m in body["members"])
        assert set((await _widths(async_db_session, ids)).values()) == {0.45}
        assert log_calls == [6]
        assert len(await _log_rows(async_db_session, ids)) == 6
        assert scheduled == [(project_id, set(ids))]

    async def test_response_outlines_are_rebuilt_in_the_same_request(
        self, client, auth_cookies, async_db_session, test_organization, test_user,
    ):
        _, floor_id, _, ids = await _seed(async_db_session, test_organization, test_user, count=2)
        response = await client.patch(f"/api/floors/{floor_id}/members/batch", cookies=auth_cookies, json={
            "items": [_item(i, {"width": 0.45}, {"width": 0.3}) for i in ids],
        })
        assert response.status_code == 200, response.text
        by_x = {m["pos_x"]: m for m in response.json()["members"]}
        # 中心 10、幅 0.45 → 9.775〜10.225（手計算）。奥行 6.0 → y は −3〜3
        assert shapely_wkt.loads(by_x[10.0]["geometry"]).bounds == pytest.approx((9.775, -3.0, 10.225, 3.0))

    async def test_one_stale_expected_stops_all_six(
        self, client, auth_cookies, async_db_session, test_organization, test_user,
    ):
        project_id, floor_id, _, ids = await _seed(async_db_session, test_organization, test_user)
        await async_db_session.execute(text("UPDATE members SET width = 0.4 WHERE id = :id"), {"id": ids[3]})
        await async_db_session.commit()
        response = await client.patch(f"/api/floors/{floor_id}/members/batch", cookies=auth_cookies, json={
            "items": [_item(i, {"width": 0.45}, {"width": 0.3}) for i in ids],
        })
        assert response.status_code == 409
        details = response.json()["error"]["details"]
        assert [c["member_id"] for c in details["conflicts"]] == [str(ids[3])]
        assert [m["id"] for m in details["members"]] == [str(ids[3])]
        widths = await _widths(async_db_session, ids)
        assert widths.pop(ids[3]) == 0.4
        assert set(widths.values()) == {0.3}
        assert await _log_rows(async_db_session, ids) == []
        stale = (await async_db_session.execute(
            select(Project.calculation_stale_at).where(Project.id == project_id))).scalar_one()
        assert stale is None

    async def test_all_conflicts_are_reported_together(
        self, client, auth_cookies, async_db_session, test_organization, test_user,
    ):
        _, floor_id, _, ids = await _seed(async_db_session, test_organization, test_user, count=3)
        await async_db_session.execute(text("UPDATE members SET width = 0.4"))
        await async_db_session.commit()
        response = await client.patch(f"/api/floors/{floor_id}/members/batch", cookies=auth_cookies, json={
            "items": [_item(i, {"width": 0.45}, {"width": 0.3}) for i in ids],
        })
        assert response.status_code == 409
        assert len(response.json()["error"]["details"]["conflicts"]) == 3

    async def test_dimension_above_limit_rolls_everything_back_and_says_which(
        self, client, auth_cookies, async_db_session, test_organization, test_user,
    ):
        _, floor_id, _, ids = await _seed(async_db_session, test_organization, test_user, count=3)
        items = [_item(i, {"width": 0.45}, {"width": 0.3}) for i in ids]
        items[2]["changes"] = {"height": 900}
        items[2]["expected"] = {"height": 0.7}
        response = await client.patch(f"/api/floors/{floor_id}/members/batch", cookies=auth_cookies, json={"items": items})
        assert response.status_code == 400
        assert "3 件目の部材" in response.json()["error"]["message"]
        assert set((await _widths(async_db_session, ids)).values()) == {0.3}
        assert await _log_rows(async_db_session, ids) == []

    async def test_locked_member_stops_the_batch(self, client, auth_cookies, async_db_session, test_organization, test_user):
        _, floor_id, _, ids = await _seed(async_db_session, test_organization, test_user, count=2)
        await async_db_session.execute(text("UPDATE members SET is_locked = true WHERE id = :id"), {"id": ids[1]})
        await async_db_session.commit()
        response = await client.patch(f"/api/floors/{floor_id}/members/batch", cookies=auth_cookies, json={
            "items": [_item(i, {"width": 0.45}, {"width": 0.3}) for i in ids],
        })
        assert response.status_code == 403
        assert set((await _widths(async_db_session, ids)).values()) == {0.3}

    async def test_same_values_count_as_no_change(
        self, client, auth_cookies, async_db_session, test_organization, test_user,
    ):
        project_id, floor_id, _, ids = await _seed(async_db_session, test_organization, test_user, count=2)
        await async_db_session.execute(text("UPDATE members SET width = 0.45 WHERE id = :id"), {"id": ids[0]})
        await async_db_session.commit()
        response = await client.patch(f"/api/floors/{floor_id}/members/batch", cookies=auth_cookies, json={
            "items": [_item(i, {"width": 0.45}, {"width": 0.3}) for i in ids],
        })
        assert response.status_code == 200, response.text
        assert (response.json()["updated_count"], response.json()["no_change_count"]) == (1, 1)
        assert len(await _log_rows(async_db_session, ids)) == 1

    async def test_all_same_values_write_nothing(
        self, client, auth_cookies, async_db_session, test_organization, test_user,
    ):
        project_id, floor_id, _, ids = await _seed(async_db_session, test_organization, test_user, count=2)
        response = await client.patch(f"/api/floors/{floor_id}/members/batch", cookies=auth_cookies, json={
            "items": [_item(i, {"width": 0.3}, {"width": 0.3}) for i in ids],
        })
        assert response.status_code == 200, response.text
        assert response.json()["updated_count"] == 0
        assert await _log_rows(async_db_session, ids) == []
        stale = (await async_db_session.execute(
            select(Project.calculation_stale_at).where(Project.id == project_id))).scalar_one()
        assert stale is None


class TestScope:
    async def test_member_of_another_floor_is_not_found(
        self, client, auth_cookies, async_db_session, test_organization, test_user,
    ):
        _, floor_id, other_floor_id, ids = await _seed(async_db_session, test_organization, test_user, count=2)
        response = await client.patch(f"/api/floors/{other_floor_id}/members/batch", cookies=auth_cookies, json={
            "items": [_item(i, {"width": 0.45}, {"width": 0.3}) for i in ids],
        })
        assert response.status_code == 404
        assert set((await _widths(async_db_session, ids)).values()) == {0.3}

    async def test_other_organization_is_not_found(
        self, client, other_auth_cookies, async_db_session, test_organization, test_user,
    ):
        _, floor_id, _, ids = await _seed(async_db_session, test_organization, test_user, count=1)
        response = await client.patch(f"/api/floors/{floor_id}/members/batch", cookies=other_auth_cookies, json={
            "items": [_item(ids[0], {"width": 0.45}, {"width": 0.3})],
        })
        assert response.status_code == 404

    async def test_member_role_can_edit_and_project_approval_stops(
        self, client, member_auth_cookies, async_db_session, test_organization, test_user,
    ):
        project_id, floor_id, _, ids = await _seed(async_db_session, test_organization, test_user, count=1)
        ok = await client.patch(f"/api/floors/{floor_id}/members/batch", cookies=member_auth_cookies, json={
            "items": [_item(ids[0], {"width": 0.45}, {"width": 0.3})],
        })
        assert ok.status_code == 200, ok.text
        await async_db_session.execute(
            text("UPDATE projects SET settings = '{\"status\": \"approved\"}' WHERE id = :id"), {"id": project_id})
        await async_db_session.commit()
        stopped = await client.patch(f"/api/floors/{floor_id}/members/batch", cookies=member_auth_cookies, json={
            "items": [_item(ids[0], {"width": 0.5}, {"width": 0.45})],
        })
        assert stopped.status_code == 409


class TestRequestLimits:
    async def test_more_than_1000_is_422(self, client, auth_cookies, async_db_session, test_organization, test_user):
        _, floor_id, _, _ = await _seed(async_db_session, test_organization, test_user, count=1)
        response = await client.patch(f"/api/floors/{floor_id}/members/batch", cookies=auth_cookies, json={
            "items": [_item(uuid4(), {"width": 0.45}, {"width": 0.3}) for _ in range(1001)],
        })
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "VALIDATION_ERROR"

    async def test_empty_is_422(self, client, auth_cookies, async_db_session, test_organization, test_user):
        _, floor_id, _, _ = await _seed(async_db_session, test_organization, test_user, count=1)
        response = await client.patch(f"/api/floors/{floor_id}/members/batch", cookies=auth_cookies, json={"items": []})
        assert response.status_code == 422

    async def test_duplicate_member_is_422(self, client, auth_cookies, async_db_session, test_organization, test_user):
        _, floor_id, _, ids = await _seed(async_db_session, test_organization, test_user, count=1)
        response = await client.patch(f"/api/floors/{floor_id}/members/batch", cookies=auth_cookies, json={
            "items": [_item(ids[0], {"width": 0.45}, {"width": 0.3})] * 2,
        })
        assert response.status_code == 422
        assert "重複" in response.json()["error"]["message"]

    async def test_missing_expected_in_one_item_is_422(self, client, auth_cookies, async_db_session, test_organization, test_user):
        _, floor_id, _, ids = await _seed(async_db_session, test_organization, test_user, count=2)
        response = await client.patch(f"/api/floors/{floor_id}/members/batch", cookies=auth_cookies, json={
            "items": [_item(ids[0], {"width": 0.45}, {"width": 0.3}), _item(ids[1], {"width": 0.45}, {})],
        })
        assert response.status_code == 422
        assert set((await _widths(async_db_session, ids)).values()) == {0.3}


@pytest_asyncio.fixture
async def rr_client(async_db_engine):
    engine = create_async_engine(
        async_db_engine.url.render_as_string(hide_password=False),
        pool_size=8,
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
                yield client
    finally:
        app.dependency_overrides.pop(get_db, None)
        await engine.dispose()


class TestConcurrentBatches:
    async def test_two_batches_at_the_same_time_never_save_partly(
        self, rr_client, auth_cookies, async_db_session, test_organization, test_user,
    ):
        _, floor_id, _, ids = await _seed(async_db_session, test_organization, test_user)
        first, second = await asyncio.gather(
            rr_client.patch(f"/api/floors/{floor_id}/members/batch", cookies=auth_cookies, json={
                "items": [_item(i, {"width": 0.45}, {"width": 0.3}) for i in ids],
            }),
            rr_client.patch(f"/api/floors/{floor_id}/members/batch", cookies=auth_cookies, json={
                "items": [_item(i, {"width": 0.5}, {"width": 0.3}) for i in reversed(ids)],
            }),
        )
        assert sorted([first.status_code, second.status_code]) == [200, 409], first.text + second.text
        winner = first if first.status_code == 200 else second
        expected_width = winner.json()["members"][0]["width"]
        assert set((await _widths(async_db_session, ids)).values()) == {expected_width}
        assert len(await _log_rows(async_db_session, ids)) == 6
