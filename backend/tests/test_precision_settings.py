"""数量の判定条件に非数値を保存して控除を黙って変えない。"""
from uuid import uuid4

import pytest
from sqlalchemy import select

from src.db.models import Floor, OperationLog, Project
from src.services.calculation_constants import resolve_small_opening_threshold
from src.services.slope_formwork import resolve_slope_n


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity", True, False, -1, "abc"])
@pytest.mark.parametrize("key", ["small_opening_threshold_m2", "slope_top_n"])
async def test_invalid_threshold_does_not_change_project(
    client, async_db_session, test_organization, test_user, auth_cookies, value, key,
):
    db = async_db_session
    project = Project(id=uuid4(), name="合成 数値条件", organization_id=test_organization.id,
                      created_by=test_user.id, settings={"small_opening_threshold_m2": .2})
    db.add(project)
    await db.commit()
    response = await client.put(f"/api/projects/{project.id}", cookies=auth_cookies,
        json={"settings": {key: value}})
    assert response.status_code == 422, response.text
    await db.refresh(project)
    assert project.settings == {"small_opening_threshold_m2": .2}
    assert project.calculation_stale_at is None
    assert not (await db.execute(select(OperationLog).where(
        OperationLog.project_id == project.id))).scalars().all()


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity", True, False])
def test_legacy_invalid_threshold_has_finite_fallback(value):
    assert resolve_small_opening_threshold({"small_opening_threshold_m2": value}) == .5
    assert resolve_slope_n({"slope_top_n": value}) == 3


async def test_custom_threshold_is_preserved_and_marks_recalculation(
    client, async_db_session, test_organization, test_user, auth_cookies,
):
    db = async_db_session
    project = Project(id=uuid4(), name="合成 案件条件", organization_id=test_organization.id,
                      created_by=test_user.id)
    db.add(project)
    await db.commit()
    response = await client.put(f"/api/projects/{project.id}", cookies=auth_cookies,
        json={"settings": {"small_opening_threshold_m2": "0.125", "edge_face_policy": "exclude"}})
    assert response.status_code == 200, response.text
    await db.refresh(project)
    assert project.settings["small_opening_threshold_m2"] == .125
    assert project.settings["edge_face_policy"] == "exclude"
    assert project.calculation_stale_at is not None


async def test_slope_threshold_change_requires_recalculation(
    client, async_db_session, test_organization, test_user, auth_cookies,
):
    project = Project(id=uuid4(), name="合成 勾配", organization_id=test_organization.id,
                      created_by=test_user.id, settings={"slope_top_n": 3})
    async_db_session.add(project)
    await async_db_session.commit()
    response = await client.put(f"/api/projects/{project.id}", cookies=auth_cookies,
        json={"settings": {"slope_top_n": 4}})
    assert response.status_code == 200, response.text
    await async_db_session.refresh(project)
    assert project.settings["slope_top_n"] == 4
    assert project.calculation_stale_at is not None
    assert "傾斜上面" in project.calculation_stale_reason


async def test_invalid_edge_policy_does_not_silently_choose_default(
    client, async_db_session, test_organization, test_user, auth_cookies,
):
    project = Project(id=uuid4(), name="合成 小口", organization_id=test_organization.id,
                      created_by=test_user.id)
    async_db_session.add(project)
    await async_db_session.commit()
    response = await client.put(f"/api/projects/{project.id}", cookies=auth_cookies,
        json={"settings": {"edge_face_policy": "automatic_guess"}})
    assert response.status_code == 422, response.text
    await async_db_session.refresh(project)
    assert not project.settings


@pytest.mark.parametrize("invalid", [
    {"width": "NaN"}, {"pos_x": "Infinity"}, {"offset_z": "-Infinity"},
    {"width": True}, {"properties": {"slope_rise": "NaN"}},
    {"properties": {"slope_faces": 1.5}}, {"properties": {"step_count": 0}},
    {"properties": {"count": False}},
])
async def test_manual_dimension_and_property_errors_are_rejected_before_write(
    client, async_db_session, test_organization, test_user, auth_cookies, invalid,
):
    project = Project(id=uuid4(), name="合成 手入力", organization_id=test_organization.id,
                      created_by=test_user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    async_db_session.add_all([project, floor])
    await async_db_session.commit()
    response = await client.post(f"/api/floors/{floor.id}/members",
        cookies=auth_cookies, json={"type": "GIR", "name": "G1", "width": .3,
        "height": .6, "depth": 5, **invalid})
    assert response.status_code == 422, response.text
    assert not (await async_db_session.execute(select(OperationLog).where(
        OperationLog.project_id == project.id))).scalars().all()
