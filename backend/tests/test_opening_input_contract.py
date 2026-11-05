"""開口の入力・表示・確定を、実APIと独立した配置条件で照合する。"""
from uuid import uuid4
from datetime import datetime

import pytest
from sqlalchemy import text

from src.db.models import Floor, Member, Opening, Project


@pytest.mark.parametrize("condition", ["stale", "overlap", "outside"])
async def test_approval_guard_preserves_quantity_and_snapshot(
    client, async_db_session, test_organization, test_user, auth_cookies, condition,
):
    db = async_db_session
    project_id, wall_id = await make_wall(db, test_organization, test_user)
    if condition == "stale":
        project = await db.get(Project, project_id)
        project.calculation_stale_at = datetime.utcnow()
        project.calculation_stale_reason = "開口の変更"
    else:
        for _ in range(2 if condition == "overlap" else 1):
            db.add(Opening(id=uuid4(), member_id=wall_id, type="OTHER",
                           width=1, height=1, offset_x=4.5 if condition == "outside" else .5,
                           offset_z=.5))
    await db.commit()
    denied = await client.post(f"/api/projects/{project_id}/approve", cookies=auth_cookies,
                              json={"safety_factor": 1.1})
    assert denied.status_code == 422, denied.text
    assert (await db.execute(text("SELECT count(*) FROM snapshots WHERE project_id=:id"),
                             {"id": project_id})).scalar_one() == 0
    quantity = (await db.execute(text(
        "SELECT formwork_area_sfcgal,is_locked_by_approval FROM members WHERE id=:id"
    ), {"id": wall_id})).one()
    assert quantity.formwork_area_sfcgal == 30
    assert not quantity.is_locked_by_approval


async def make_wall(db, org, user, settings=None):
    project = Project(id=uuid4(), name="合成 開口入力", organization_id=org.id,
                      created_by=user.id, settings=settings)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    wall = Member(id=uuid4(), floor_id=floor.id, name="W1", type="WAL",
                  width=5, depth=.2, height=3, pos_x=0, pos_y=0, pos_z=1.5,
                  formwork_area=30, formwork_area_sfcgal=30, concrete_volume=3)
    db.add_all([project, floor, wall])
    await db.commit()
    return project.id, wall.id


@pytest.mark.parametrize("invalid", [
    {"width": 0}, {"width": -1}, {"height": -2},
    {"width": "NaN"}, {"offset_x": "Infinity"},
    {"shape": "circle", "diameter": "NaN"},
])
async def test_invalid_opening_is_rejected_before_any_write(
    client, async_db_session, test_organization, test_user, auth_cookies, invalid,
):
    db = async_db_session
    project_id, wall_id = await make_wall(db, test_organization, test_user)
    response = await client.post(f"/api/members/{wall_id}/openings", cookies=auth_cookies,
                                 json={"type": "OTHER", "width": 1, "height": 1, **invalid})
    assert response.status_code == 422, response.text
    assert (await db.execute(text("SELECT count(*) FROM openings WHERE member_id=:id"),
                             {"id": wall_id})).scalar_one() == 0
    assert (await db.execute(text("SELECT count(*) FROM operation_logs WHERE project_id=:id"),
                             {"id": project_id})).scalar_one() == 0


async def test_project_threshold_matches_saved_opening_status_and_list(
    client, async_db_session, test_organization, test_user, auth_cookies,
):
    db = async_db_session
    project_id, wall_id = await make_wall(db, test_organization, test_user,
                                         {"small_opening_threshold_m2": .2})
    created = await client.post(f"/api/members/{wall_id}/openings", cookies=auth_cookies,
                                json={"type": "OTHER", "width": .7, "height": .7})
    assert created.status_code == 200, created.text
    response = await client.get(f"/api/members/{wall_id}/openings", cookies=auth_cookies)
    body = response.json()
    assert body["small_opening_threshold_m2"] == .2
    assert body["openings"][0]["is_deducted"] is True
    reason = (await db.execute(text(
        "SELECT input_values,output_value FROM calculation_reasons "
        "WHERE project_id=:id AND calculation_type='opening_deduction'"
    ), {"id": project_id})).one()
    assert reason.input_values["threshold"] == .2
    assert reason.output_value == .49


async def test_wall_count_needs_distinct_positions_before_approval(
    client, async_db_session, test_organization, test_user, auth_cookies,
):
    db = async_db_session
    project_id, wall_id = await make_wall(db, test_organization, test_user)
    created = await client.post(f"/api/projects/{project_id}/openings/bulk", cookies=auth_cookies,
        json=[{"member_id": str(wall_id), "type": "WINDOW", "name": "W", "count": 2,
               "width": 1, "height": 1, "offset_x": .5, "offset_z": .5}])
    assert created.status_code == 200, created.text
    assert created.json()["created"] == 2
    listing = (await client.get(f"/api/members/{wall_id}/openings", cookies=auth_cookies)).json()
    assert all(o["placement_warning"] for o in listing["openings"])
    readiness = (await client.get(f"/api/projects/{project_id}/readiness", cookies=auth_cookies)).json()
    assert any(i["key"] == "opening_placement" and i["level"] == "warning" for i in readiness["items"])
    denied = await client.post(f"/api/projects/{project_id}/approve", cookies=auth_cookies,
                              json={"safety_factor": 1})
    assert denied.status_code == 422, denied.text
    assert (await db.execute(text("SELECT count(*) FROM snapshots WHERE project_id=:id"),
                             {"id": project_id})).scalar_one() == 0
    assert (await db.execute(text("SELECT formwork_area_sfcgal FROM members WHERE id=:id"),
                             {"id": wall_id})).scalar_one() == 30
    opening_id = listing["openings"][1]["id"]
    moved = await client.put(f"/api/openings/{opening_id}", cookies=auth_cookies,
        json={"type": "WINDOW", "width": 1, "height": 1, "offset_x": 2.5, "offset_z": .5})
    assert moved.status_code == 200, moved.text
    listing = (await client.get(f"/api/members/{wall_id}/openings", cookies=auth_cookies)).json()
    assert all(o["placement_warning"] is None for o in listing["openings"])
    stale = await client.post(f"/api/projects/{project_id}/approve", cookies=auth_cookies,
                              json={"safety_factor": 1})
    assert stale.status_code == 422
    assert "再実行" in stale.text
    # 本番ワーカーのfallback経路を実行し、A/B双方とhash保存の成功でstaleを下ろす。
    # 印だけを手でNULLへ戻して承認を通すテストにはしない。
    from src.tasks.calculation_tasks import run_legacy_geometry_fallback
    result = await run_legacy_geometry_fallback(db, project_id, datetime.utcnow())
    assert result["estimation_ok"] is True
    assert result["stale_cleared"] is True
    accepted = await client.post(f"/api/projects/{project_id}/approve", cookies=auth_cookies,
                                 json={"safety_factor": 1})
    assert accepted.status_code == 200, accepted.text


@pytest.mark.parametrize("second,overlap", [
    ((1, 0, "rect"), False),  # 接する矩形
    ((.5, 0, "rect"), True),
    ((.8, .8, "circle"), False),  # 外接矩形は重なるが円同士は離れる
    ((.6, .6, "circle"), True),
    ((1, 0, "circle"), False),  # 接する円
])
def test_placement_uses_actual_shapes_and_allows_touching(second, overlap):
    from types import SimpleNamespace
    from src.services.opening_input_review import review_wall_openings
    x, z, shape = second
    first = SimpleNamespace(id="a", width=1, height=1, diameter=1,
                            offset_x=0, offset_z=0, shape=shape)
    other = SimpleNamespace(id="b", width=1, height=1, diameter=1,
                            offset_x=x, offset_z=z, shape=shape)
    wall = SimpleNamespace(type="WAL", width=5, depth=.2, height=3)
    assert bool(review_wall_openings(wall, [first, other])) is overlap


async def test_outside_opening_is_visible_and_cannot_be_approved(
    client, async_db_session, test_organization, test_user, auth_cookies,
):
    db = async_db_session
    project_id, wall_id = await make_wall(db, test_organization, test_user)
    created = await client.post(f"/api/members/{wall_id}/openings", cookies=auth_cookies,
        json={"type": "OTHER", "width": 1, "height": 1, "offset_x": 4.5, "offset_z": .5})
    assert created.status_code == 200, created.text
    listing = (await client.get(f"/api/members/{wall_id}/openings", cookies=auth_cookies)).json()
    assert "範囲" in listing["openings"][0]["placement_warning"]
    rejected = await client.post(f"/api/projects/{project_id}/approve", cookies=auth_cookies,
                                 json={"safety_factor": 1})
    assert rejected.status_code == 422, rejected.text


async def test_invalid_bulk_is_atomic_and_invalid_edit_preserves_saved_input(
    client, async_db_session, test_organization, test_user, auth_cookies,
):
    db = async_db_session
    project_id, wall_id = await make_wall(db, test_organization, test_user)
    row = {"member_id": str(wall_id), "type": "WINDOW", "width": 1, "height": 1}
    failed = await client.post(f"/api/projects/{project_id}/openings/bulk", cookies=auth_cookies,
                              json=[row, {**row, "width": 0}])
    assert failed.status_code == 400
    assert (await db.execute(text("SELECT count(*) FROM openings WHERE member_id=:id"),
                             {"id": wall_id})).scalar_one() == 0
    created = await client.post(f"/api/members/{wall_id}/openings", cookies=auth_cookies, json=row)
    assert created.status_code == 200, created.text
    opening_id = created.json()["id"]
    edited = await client.put(f"/api/openings/{opening_id}", cookies=auth_cookies,
                              json={**row, "height": -2})
    assert edited.status_code == 422, edited.text
    saved = (await client.get(f"/api/members/{wall_id}/openings", cookies=auth_cookies)).json()["openings"]
    assert len(saved) == 1
    assert saved[0]["width"] == saved[0]["height"] == 1


@pytest.mark.parametrize("x,z,overlap", [(1, 0, False), (.9, .9, False), (.7, .7, True)])
def test_circle_rectangle_overlap_does_not_use_bounding_box(x, z, overlap):
    from types import SimpleNamespace
    from src.services.opening_input_review import review_wall_openings
    circle = SimpleNamespace(id="a", width=1, height=1, diameter=1,
                             offset_x=0, offset_z=0, shape="circle")
    rect = SimpleNamespace(id="b", width=1, height=1, diameter=None,
                           offset_x=x, offset_z=z, shape="rect")
    wall = SimpleNamespace(type="WAL", width=5, depth=.2, height=3)
    assert bool(review_wall_openings(wall, [circle, rect])) is overlap
    # 箇所数入力のSLBを壁の物理配置契約へ勝手に変更しない。
    wall.type = "SLB"
    assert review_wall_openings(wall, [rect, rect]) == {}


async def test_edit_rebuilds_previously_calculated_opening_geometry(
    client, async_db_session, test_organization, test_user, auth_cookies,
):
    from src.services.opening_service import OpeningProcessingService
    from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial
    db = async_db_session
    project_id, wall_id = await make_wall(db, test_organization, test_user)
    created = await client.post(f"/api/members/{wall_id}/openings", cookies=auth_cookies,
        json={"type": "WINDOW", "width": 1, "height": 1, "offset_x": .5, "offset_z": .5})
    assert created.status_code == 200
    opening_id = created.json()["id"]
    await Spatial.generate_polygons_from_params(db, project_id)
    await OpeningProcessingService.ensure_wkt_for_project(db, project_id)
    old = (await db.execute(text("SELECT ST_AsText(geometry) FROM openings WHERE id=:id"),
                           {"id": opening_id})).scalar_one()
    assert old
    updated = await client.put(f"/api/openings/{opening_id}", cookies=auth_cookies,
        json={"type": "WINDOW", "width": 1.5, "height": 1, "offset_x": 2.5, "offset_z": .5})
    assert updated.status_code == 200
    await OpeningProcessingService.ensure_wkt_for_project(db, project_id)
    current = (await db.execute(text(
        "SELECT ST_AsText(geometry) AS wkt, ST_XMax(geometry)-ST_XMin(geometry) AS width "
        "FROM openings WHERE id=:id"), {"id": opening_id})).one()
    assert current.wkt != old
    assert current.width == pytest.approx(1.5)


def test_rotated_wall_uses_its_local_length_instead_of_axis_aligned_bounds():
    from types import SimpleNamespace
    from geoalchemy2.shape import from_shape
    from shapely.affinity import rotate
    from shapely.geometry import box
    from src.services.opening_input_review import review_wall_openings
    geometry = rotate(box(0, 0, 5, .2), 45)
    xmin, ymin, xmax, ymax = geometry.bounds
    wall = SimpleNamespace(type="WAL", width=xmax-xmin, depth=ymax-ymin, height=3,
                           geometry=from_shape(geometry, srid=0))
    opening = SimpleNamespace(id="a", width=.5, height=1, diameter=None,
                              offset_x=4, offset_z=1, shape="rect")
    assert review_wall_openings(wall, [opening]) == {}
    opening.offset_x = 4.6
    assert "範囲" in review_wall_openings(wall, [opening])["a"]
