"""古い数量・計算できていない数量をロックで確定させない（2026-11-06）。

高さ 3.0→4.0 の直後にロックすると 7.20㎡ のまま確定していた（手計算 9.60㎡）。
"""
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from sqlalchemy import text

from src.db.models import Floor, Member, Project


async def _seed(db, org, user, **member_values):
    project = Project(id=uuid4(), name="ロックの条件", organization_id=org.id, created_by=user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    values = dict(type="COL", name="C1", width=0.6, depth=0.6, height=3.0, pos_x=0.0, pos_y=0.0, pos_z=1.5,
                  formwork_area=7.2, concrete_volume=1.08)
    values.update(member_values)
    member = Member(id=uuid4(), floor_id=floor.id, **values)
    db.add_all([project, floor, member])
    await db.commit()
    return project, floor, member


async def _lock_patch(client, cookies, member_id):
    return await client.patch(f"/api/members/{member_id}", cookies=cookies,
                              json={"changes": {"is_locked": True}, "expected": {"is_locked": False}})


async def _lock_put(client, cookies, member_id):
    current = (await client.get(f"/api/members/{member_id}", cookies=cookies)).json()
    keys = ("type", "name", "width", "height", "depth", "pos_x", "pos_y", "pos_z",
            "offset_x", "offset_y", "offset_z", "geometry")
    return await client.put(f"/api/members/{member_id}", cookies=cookies,
                            json={**{key: current[key] for key in keys}, "is_locked": True})


LOCKERS = {"PATCH": _lock_patch, "PUT": _lock_put}


async def _is_locked(db, member_id):
    db.expire_all()
    return (await db.execute(text("SELECT is_locked FROM members WHERE id = :id"), {"id": member_id})).scalar_one()


@pytest.mark.parametrize("method", LOCKERS)
async def test_lock_refused_while_recalculation_is_needed(
    client, async_db_session, test_organization, test_user, auth_cookies, method,
):
    project, _, member = await _seed(async_db_session, test_organization, test_user)
    member_id = member.id
    project.calculation_stale_at = datetime.now(timezone.utc).replace(tzinfo=None)
    project.calculation_stale_reason = "部材の更新"
    await async_db_session.commit()
    response = await LOCKERS[method](client, auth_cookies, member_id)
    assert response.status_code == 409, response.text
    assert "再計算してからロック" in response.text
    assert await _is_locked(async_db_session, member_id) is False


@pytest.mark.parametrize("method", LOCKERS)
@pytest.mark.parametrize("values,message", [
    (dict(formwork_area=None, formwork_area_sfcgal=None), "計算できていない"),
    (dict(formwork_area=0, formwork_area_sfcgal=None), "計算できていない"),
    (dict(type="STR", width=1.2, depth=3.0, height=1.75, properties={"riser": 175, "tread": 300}), "段数"),
])
async def test_lock_refused_without_a_calculated_quantity(
    client, async_db_session, test_organization, test_user, auth_cookies, method, values, message,
):
    _, _, member = await _seed(async_db_session, test_organization, test_user, **values)
    member_id = member.id
    response = await LOCKERS[method](client, auth_cookies, member_id)
    assert response.status_code == 409, response.text
    assert message in response.text
    assert await _is_locked(async_db_session, member_id) is False


@pytest.mark.parametrize("method", LOCKERS)
async def test_calculated_member_locks_and_keeps_the_project_calculated(
    client, async_db_session, test_organization, test_user, auth_cookies, method,
):
    """ロックは数量の入力ではない。要再計算を立てると次の部材をロックできなくなる"""
    project, floor, member = await _seed(async_db_session, test_organization, test_user)
    member_id = member.id
    second = Member(id=uuid4(), floor_id=floor.id, type="COL", name="C2", width=0.6, depth=0.6, height=3.0,
                    pos_x=10.0, pos_y=0.0, pos_z=1.5, formwork_area=7.2, concrete_volume=1.08)
    second_id = second.id
    async_db_session.add(second)
    await async_db_session.commit()
    assert (await LOCKERS[method](client, auth_cookies, member_id)).status_code == 200
    assert (await LOCKERS[method](client, auth_cookies, second_id)).status_code == 200
    assert await _is_locked(async_db_session, member_id) is True
    assert await _is_locked(async_db_session, second_id) is True


async def test_lock_with_a_dimension_change_in_the_same_request_is_refused(
    client, async_db_session, test_organization, test_user, auth_cookies,
):
    _, _, member = await _seed(async_db_session, test_organization, test_user)
    member_id = member.id
    response = await client.patch(f"/api/members/{member_id}", cookies=auth_cookies, json={
        "changes": {"is_locked": True, "height": 4.0}, "expected": {"is_locked": False, "height": 3.0}})
    assert response.status_code == 409, response.text
    assert await _is_locked(async_db_session, member_id) is False


async def test_unlock_is_always_possible_and_marks_recalculation(
    client, async_db_session, test_organization, test_user, auth_cookies,
):
    project, _, member = await _seed(async_db_session, test_organization, test_user,
                                     is_locked=True, formwork_area=None)
    member_id = member.id
    project.calculation_stale_at = datetime.now(timezone.utc).replace(tzinfo=None)
    await async_db_session.commit()
    response = await client.patch(f"/api/members/{member_id}", cookies=auth_cookies,
                                  json={"changes": {"is_locked": False}, "expected": {"is_locked": True}})
    assert response.status_code == 200, response.text
    assert await _is_locked(async_db_session, member_id) is False


async def test_bulk_lock_follows_the_same_rule(
    client, async_db_session, test_organization, test_user, auth_cookies,
):
    project, floor, member = await _seed(async_db_session, test_organization, test_user)
    member_id = member.id
    project.calculation_stale_at = datetime.now(timezone.utc).replace(tzinfo=None)
    await async_db_session.commit()
    response = await client.patch(f"/api/floors/{floor.id}/members/bulk-update", cookies=auth_cookies,
                                  json={"member_ids": [str(member_id)], "updates": {"is_locked": True}})
    assert response.status_code == 409, response.text
    assert await _is_locked(async_db_session, member_id) is False
