"""確認保存後の単体再計算は、明示された非矩形の輪郭を上書きしない。"""
from uuid import uuid4
from pathlib import Path

import pytest
from sqlalchemy import text

from src.db.models import Floor, Grid, Member, Project
from src.db.queries import spatial_queries as sq
from src.services.calculation_scope_review import project_calculation_scope
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial


SHAPES = [
    ("L", "POLYGON((0 0,3 0,3 1,1 1,1 3,0 3,0 0))", 3, 1.5, 5),
    ("hole", "POLYGON((0 0,5 0,5 5,0 5,0 0),(2 2,2 3,3 3,3 2,2 2))", 5, 2.5, 24),
    ("rotated", "POLYGON((0 1,1 0,2 1,1 2,0 1))", 2, 1, 2),
]


@pytest.mark.parametrize("bulk", [False, True])
@pytest.mark.parametrize("name,wkt,width,center,area", SHAPES)
async def test_creation_uses_the_submitted_outline_for_actual_volume(
    client, auth_cookies, async_db_session, test_organization, test_user,
    bulk, name, wkt, width, center, area,
):
    db = async_db_session
    project = Project(id=uuid4(), name="explicit outline create", created_by=test_user.id,
                      organization_id=test_organization.id, quantity_basis="shop")
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    db.add_all([project, floor])
    await db.commit()
    payload = {"type": "SLB", "name": name, "width": width, "depth": width, "height": .2,
               "pos_x": center, "pos_y": center, "pos_z": .1, "geometry": wkt,
               "properties": {"input_review": {"basis": "shop", "note": "explicit outline fixture",
                   "dimensions_checked": True, "position_checked": True,
                   "level_reference": "bottom", "level_value_m": 0, "level_datum": "floor"}},
               "confirm_input": True}
    endpoint = f"/api/floors/{floor.id}/members" + ("/bulk" if bulk else "")
    response = await client.post(endpoint, cookies=auth_cookies, json=[payload] if bulk else payload)
    assert response.status_code == 200, response.text
    member = response.json()[0] if bulk else response.json()
    assert member["input_status"]["is_confirmed"] is True
    row = (await db.execute(text(
        "SELECT ST_Equals(geometry, ST_GeomFromText(:wkt, 0)), "
        "ST_Area(geometry), ST_Volume(solid_geometry) FROM members WHERE id=:id"
    ), {"id": member["id"], "wkt": wkt})).one()
    assert row[0] is True
    assert row[1:] == pytest.approx((area, area * .2))


@pytest.mark.parametrize("bulk", [False, True])
async def test_creation_rejects_outline_dimension_mismatch(
    client, auth_cookies, async_db_session, test_organization, test_user, bulk,
):
    db = async_db_session
    project = Project(id=uuid4(), name="outline mismatch", created_by=test_user.id,
                      organization_id=test_organization.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    db.add_all([project, floor])
    await db.commit()
    fid = floor.id
    payload = {"type": "SLB", "name": "bad", "width": 4, "depth": 3, "height": .2,
               "pos_x": 2, "pos_y": 1.5, "geometry": SHAPES[0][1]}
    response = await client.post(f"/api/floors/{fid}/members" + ("/bulk" if bulk else ""),
                                 cookies=auth_cookies, json=[payload] if bulk else payload)
    assert response.status_code == 422, response.text
    await db.rollback()
    assert (await db.execute(text("SELECT count(*) FROM members WHERE floor_id=:id"),
                             {"id": fid})).scalar_one() == 0


@pytest.mark.parametrize("wkt", [
    "POLYGON EMPTY", "LINESTRING(0 0, 1 1)", "POLYGON((0 0,2 2,0 2,2 0,0 0))",
    "POLYGON Z((0 0 0,1 0 1,1 1 0,0 0 0))", "not a polygon",
])
def test_invalid_plan_outline_rejected_before_database(wkt):
    from pydantic import ValidationError
    from src.api.members import MemberCreate
    with pytest.raises(ValidationError):
        MemberCreate(type="SLB", name="bad", geometry=wkt)


@pytest.mark.parametrize("bulk", [False, True])
async def test_outline_creation_retains_grid_offsets_and_confirms_resolved_position(
    client, auth_cookies, async_db_session, test_organization, test_user, bulk,
):
    db = async_db_session
    project = Project(id=uuid4(), name="grid outline", created_by=test_user.id,
                      organization_id=test_organization.id, quantity_basis="shop")
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    gx = Grid(id=uuid4(), floor_id=floor.id, axis_type="X", label="X1", coordinate=10)
    gy = Grid(id=uuid4(), floor_id=floor.id, axis_type="Y", label="Y1", coordinate=20)
    db.add_all([project, floor, gx, gy])
    ddl = (Path(__file__).parents[1] / "src/db/triggers.sql").read_text()
    function = ddl.split("CREATE OR REPLACE FUNCTION sync_member_position()", 1)[1].split("$$ LANGUAGE plpgsql;", 1)[0]
    trigger = ddl.split("CREATE TRIGGER trg_sync_member_position", 1)[1].split(";", 1)[0]
    await db.execute(text("CREATE OR REPLACE FUNCTION sync_member_position()" + function + "$$ LANGUAGE plpgsql;"))
    await db.execute(text("CREATE TRIGGER trg_sync_member_position" + trigger + ";"))
    await db.commit()
    shape = "POLYGON((8.75 19.25,11.75 19.25,11.75 20.25,9.75 20.25,9.75 22.25,8.75 22.25,8.75 19.25))"
    payload = {"type": "SLB", "name": "grid L", "width": 3, "depth": 3, "height": .2,
               "grid_id_x": str(gx.id), "grid_id_y": str(gy.id), "offset_x": .25, "offset_y": .75,
               "pos_x": 0, "pos_y": 0, "geometry": shape, "confirm_input": True,
               "properties": {"input_review": {"basis": "shop", "note": "grid offsets fixture",
                   "dimensions_checked": True, "position_checked": True,
                   "level_reference": "bottom", "level_value_m": 0, "level_datum": "floor"}}}
    response = await client.post(f"/api/floors/{floor.id}/members" + ("/bulk" if bulk else ""),
                                 cookies=auth_cookies, json=[payload] if bulk else payload)
    assert response.status_code == 200, response.text
    row = response.json()[0] if bulk else response.json()
    assert row["grid_id_x"] == str(gx.id) and row["grid_id_y"] == str(gy.id)
    assert (row["pos_x"], row["pos_y"], row["offset_x"], row["offset_y"]) == pytest.approx((10.25, 20.75, .25, .75))
    saved = (await client.get(f"/api/members/{row['id']}", cookies=auth_cookies)).json()
    assert saved["input_status"]["is_confirmed"] is True
    quantity = (await db.execute(text(
        "SELECT ST_Area(geometry), ST_Volume(solid_geometry) FROM members WHERE id=:id"
    ), {"id": row["id"]})).one()
    assert quantity == pytest.approx((5, 1))


async def seed(db, organization, user, name, wkt, width, center):
    project = Project(id=uuid4(), name="shape preservation", created_by=user.id,
                      organization_id=organization.id, quantity_basis="shop")
    floor = Floor(id=uuid4(), project_id=project.id, name="2F", elevation=4)
    member = Member(id=uuid4(), floor_id=floor.id, type="COL", name=name,
                    width=width, depth=width, height=3, pos_x=center, pos_y=center, pos_z=1.5,
                    geometry=wkt, concrete_volume=0, is_confirmed=False,
                    ai_extracted={"input_evidence":{}}, properties={"input_review":{
                        "basis":"shop", "note":"fixed explicit outline",
                        "dimensions_checked":True, "position_checked":True,
                        "level_reference":"bottom", "level_datum":"floor", "level_value_m":0}})
    db.add_all([project, floor, member])
    await db.commit()
    return project, member


@pytest.mark.parametrize("name,wkt,width,center,area", SHAPES)
async def test_cluster_query_preserves_nonrectangular_outline_and_volume(
    async_db_session, test_organization, test_user, name,wkt,width,center,area,
):
    db=async_db_session
    project, member=await seed(db,test_organization,test_user,name,wkt,width,center)
    pid,mid=project.id,member.id
    before=(await db.execute(text("SELECT ST_AsEWKB(geometry) FROM members WHERE id=:id"),{"id":mid})).scalar_one()
    await db.execute(sq.UPDATE_MEMBER_GEOMETRY_FROM_PARAMS,{"mid":mid})
    saved=(await db.execute(text("SELECT ST_AsEWKB(geometry),ST_Volume(solid_geometry),ST_ZMin(solid_geometry) FROM members WHERE id=:id"),{"id":mid})).one()
    assert saved[0] == before
    assert saved[1] == pytest.approx(area*3)
    assert saved[2] == 4
    # 古い通常入口も、単体確認後に矩形へ戻さない。
    await Spatial.run_full_pipeline(db,pid)
    after=(await db.execute(text("SELECT ST_AsEWKB(geometry),ST_Volume(solid_geometry) FROM members WHERE id=:id"),{"id":mid})).one()
    assert after[0] == before
    assert after[1] == pytest.approx(area*3)


@pytest.mark.parametrize("resend_geometry", [True, False])
async def test_http_confirmation_background_preserves_explicit_shape(
    client,auth_cookies,async_db_session,test_organization,test_user,resend_geometry,
):
    db=async_db_session
    name,wkt,width,center,area=SHAPES[0]
    project,member=await seed(db,test_organization,test_user,name,wkt,width,center)
    pid,mid=project.id,member.id
    properties=member.properties
    before=(await db.execute(text("SELECT ST_AsEWKB(geometry) FROM members WHERE id=:id"),{"id":mid})).scalar_one()
    payload={
        "type":"COL","name":name,"width":width,"depth":width,"height":3,
        "pos_x":center,"pos_y":center,"pos_z":1.5,"geometry":wkt,
        "properties":properties,"confirm_input":True,
    }
    if not resend_geometry:
        payload.pop("geometry")
    response=await client.put(f"/api/members/{mid}",cookies=auth_cookies,json=payload)
    assert response.status_code == 200,response.text
    assert response.json()["input_status"]["is_confirmed"] is True
    # ASGIのbackgroundを省略せず、実cluster実行後の保存形状を検査する。
    saved=(await db.execute(text("SELECT ST_AsEWKB(geometry),ST_Volume(solid_geometry) FROM members WHERE id=:id"),{"id":mid})).one()
    assert saved[0] == before
    assert saved[1] == pytest.approx(area*3)
    # 裏の処理は数量を書かない（数量の正は積算実行だけ）。範囲外形状の指摘は保存数量に
    # 対するものなので、再計算で幾何計算値を作ってから確かめる。
    await Spatial.run_optimized_pipeline(db,pid,force_recalc=True)
    scope=await project_calculation_scope(db,project)
    assert any(i["code"]=="OUTSIDE_VERIFIED_SHAPE" for i in scope["issues"])


async def test_cluster_query_still_applies_rectangular_dimension_change(
    async_db_session,test_organization,test_user,
):
    db=async_db_session
    _,member=await seed(db,test_organization,test_user,"rectangle",
        "POLYGON((0 0,2 0,2 2,0 2,0 0))",2,1)
    mid=member.id
    await db.execute(text("UPDATE members SET width=4 WHERE id=:id"),{"id":mid})
    await db.execute(sq.UPDATE_MEMBER_GEOMETRY_FROM_PARAMS,{"mid":mid})
    row=(await db.execute(text("SELECT ST_Area(geometry),ST_Volume(solid_geometry) FROM members WHERE id=:id"),{"id":mid})).one()
    assert row[0] == 8
    assert row[1] == pytest.approx(24)


@pytest.mark.parametrize("resend_geometry", [False, True])
async def test_nonrectangular_dimension_only_edit_is_rejected_atomically(
    client, auth_cookies, async_db_session, test_organization, test_user, resend_geometry,
):
    db = async_db_session
    name, wkt, width, center, _ = SHAPES[0]
    _, member = await seed(db, test_organization, test_user, name, wkt, width, center)
    mid = member.id
    payload = {"type": "COL", "name": name, "width": 4, "depth": width, "height": 3,
               "pos_x": center, "pos_y": center, "pos_z": 1.5,
               "properties": member.properties, "confirm_input": True}
    if resend_geometry:
        payload["geometry"] = wkt
    response = await client.put(f"/api/members/{mid}", cookies=auth_cookies, json=payload)
    assert response.status_code == 422, response.text
    assert "輪郭" in response.text
    saved = (await db.execute(text(
        "SELECT width, is_confirmed, ST_Equals(geometry, ST_GeomFromText(:shape, 0)) "
        "FROM members WHERE id=:id"), {"id": mid, "shape": wkt})).one()
    assert saved == (width, False, True)


@pytest.mark.parametrize("resend_geometry", [False, True])
async def test_nonrectangular_position_edit_moves_the_actual_outline(
    client, auth_cookies, async_db_session, test_organization, test_user, resend_geometry,
):
    db = async_db_session
    name, wkt, width, center, area = SHAPES[0]
    _, member = await seed(db, test_organization, test_user, name, wkt, width, center)
    mid = member.id
    payload = {"type": "COL", "name": name, "width": width, "depth": width, "height": 3,
               "pos_x": center + 0.001, "pos_y": center - 0.25, "pos_z": 1.5,
               "properties": member.properties, "confirm_input": True}
    if resend_geometry:
        payload["geometry"] = wkt
    response = await client.put(f"/api/members/{mid}", cookies=auth_cookies, json=payload)
    assert response.status_code == 200, response.text
    assert response.json()["input_status"]["is_confirmed"] is True
    saved = (await db.execute(text(
        "SELECT ST_XMin(geometry), ST_YMin(geometry), ST_Area(geometry), "
        "ST_Volume(solid_geometry), ST_XMin(solid_geometry) FROM members WHERE id=:id"
    ), {"id": mid})).one()
    assert saved == pytest.approx((0.001, -0.25, area, area * 3, 0.001))


@pytest.mark.parametrize("resend_geometry", [False, True])
@pytest.mark.parametrize("adopted_x", [1.5, 1.6])
async def test_confirmation_repairs_legacy_outline_position_mismatch(
    client, auth_cookies, async_db_session, test_organization, test_user,
    resend_geometry, adopted_x,
):
    db = async_db_session
    name, wkt, width, center, area = SHAPES[0]
    _, member = await seed(db, test_organization, test_user, name, wkt, width, center)
    mid = member.id
    # 旧行の採用位置だけが輪郭のbbox中心からずれている状態。
    member.pos_x = 1.6
    await db.commit()
    payload = {"type": "COL", "name": name, "width": width, "depth": width, "height": 3,
               "pos_x": adopted_x, "pos_y": center, "pos_z": 1.5,
               "properties": member.properties, "confirm_input": True}
    if resend_geometry:
        payload["geometry"] = wkt
    response = await client.put(f"/api/members/{mid}", cookies=auth_cookies, json=payload)
    assert response.status_code == 200, response.text
    assert response.json()["input_status"]["is_confirmed"] is True
    saved = (await client.get(f"/api/members/{mid}", cookies=auth_cookies)).json()
    assert saved["input_status"]["is_confirmed"] is True
    shape = (await db.execute(text(
        "SELECT pos_x, (ST_XMin(geometry) + ST_XMax(geometry))/2, ST_Area(geometry), "
        "ST_Volume(solid_geometry), ST_XMin(solid_geometry) FROM members WHERE id=:id"
    ), {"id": mid})).one()
    assert shape == pytest.approx((adopted_x, adopted_x, area, area * 3, adopted_x - center))


@pytest.mark.parametrize("resend_geometry", [False, True])
async def test_legacy_outline_mismatch_uses_resolved_grid_position(
    client, auth_cookies, async_db_session, test_organization, test_user, resend_geometry,
):
    db = async_db_session
    name, wkt, width, center, area = SHAPES[0]
    _, member = await seed(db, test_organization, test_user, name, wkt, width, center)
    mid = member.id
    member.pos_x = 1.6
    gx = Grid(id=uuid4(), floor_id=member.floor_id, axis_type="X", label="X1", coordinate=10)
    gy = Grid(id=uuid4(), floor_id=member.floor_id, axis_type="Y", label="Y1", coordinate=20)
    db.add_all([gx, gy])
    ddl = (Path(__file__).parents[1] / "src/db/triggers.sql").read_text()
    function = ddl.split("CREATE OR REPLACE FUNCTION sync_member_position()", 1)[1].split("$$ LANGUAGE plpgsql;", 1)[0]
    trigger = ddl.split("CREATE TRIGGER trg_sync_member_position", 1)[1].split(";", 1)[0]
    await db.execute(text("CREATE OR REPLACE FUNCTION sync_member_position()" + function + "$$ LANGUAGE plpgsql;"))
    await db.execute(text("CREATE TRIGGER trg_sync_member_position" + trigger + ";"))
    await db.commit()
    payload = {"type": "COL", "name": name, "width": width, "depth": width, "height": 3,
               "grid_id_x": str(gx.id), "grid_id_y": str(gy.id), "offset_x": .25, "offset_y": .75,
               "pos_x": 0, "pos_y": 0, "pos_z": 1.5,
               "properties": member.properties, "confirm_input": True}
    if resend_geometry:
        payload["geometry"] = wkt
    response = await client.put(f"/api/members/{mid}", cookies=auth_cookies, json=payload)
    assert response.status_code == 200, response.text
    saved = (await client.get(f"/api/members/{mid}", cookies=auth_cookies)).json()
    assert saved["input_status"]["is_confirmed"] is True
    shape = (await db.execute(text(
        "SELECT pos_x, pos_y, ST_XMin(geometry), ST_YMin(geometry), ST_Area(geometry), "
        "ST_Volume(solid_geometry) FROM members WHERE id=:id"
    ), {"id": mid})).one()
    assert shape == pytest.approx((10.25, 20.75, 8.75, 19.25, area, area * 3))


async def test_legacy_outline_position_can_be_saved_with_missing_dimension(
    client, auth_cookies, async_db_session, test_organization, test_user,
):
    db = async_db_session
    name, wkt, width, center, area = SHAPES[0]
    _, member = await seed(db, test_organization, test_user, name, wkt, width, center)
    mid = member.id
    member.pos_x = 1.6
    await db.commit()
    payload = {"type": "COL", "name": name, "width": 0, "depth": width, "height": 3,
               "pos_x": 1.6, "pos_y": center, "pos_z": 1.5,
               "properties": member.properties}
    response = await client.put(f"/api/members/{mid}", cookies=auth_cookies, json=payload)
    assert response.status_code == 200, response.text
    assert response.json()["input_status"]["missing_fields"] == ["width"]
    assert response.json()["input_status"]["is_confirmed"] is False
    shape = (await db.execute(text(
        "SELECT width, ST_XMin(geometry), ST_Area(geometry) FROM members WHERE id=:id"
    ), {"id": mid})).one()
    assert shape == pytest.approx((0, .1, area))


async def test_changed_nonrectangular_outline_must_match_dimensions_and_position(
    client, auth_cookies, async_db_session, test_organization, test_user,
):
    db = async_db_session
    name, wkt, width, center, _ = SHAPES[0]
    _, member = await seed(db, test_organization, test_user, name, wkt, width, center)
    mid = member.id
    payload = {"type": "COL", "name": name, "width": width, "depth": width, "height": 3,
               "pos_x": center, "pos_y": center, "pos_z": 1.5,
               "properties": member.properties, "confirm_input": True,
               "geometry": "POLYGON((0 0,4 0,4 1,1 1,1 3,0 3,0 0))"}
    response = await client.put(f"/api/members/{mid}", cookies=auth_cookies, json=payload)
    assert response.status_code == 422, response.text
    assert "一致しません" in response.text
    # 共通ASGI fixtureは例外時rollbackを省くため、実get_dbと同じ境界を再現する。
    await db.rollback()
    saved = (await db.execute(text(
        "SELECT width, is_confirmed, ST_Equals(geometry, ST_GeomFromText(:shape, 0)) "
        "FROM members WHERE id=:id"), {"id": mid, "shape": wkt})).one()
    assert saved == (width, False, True)
    payload.update(width=4, pos_x=2)
    response = await client.put(f"/api/members/{mid}", cookies=auth_cookies, json=payload)
    assert response.status_code == 200, response.text
    saved = (await db.execute(text(
        "SELECT ST_Area(geometry), ST_Volume(solid_geometry) FROM members WHERE id=:id"
    ), {"id": mid})).one()
    assert saved == pytest.approx((6, 18))


async def test_nonrectangular_dimension_can_be_cleared_and_restored_to_outline(
    client, auth_cookies, async_db_session, test_organization, test_user,
):
    db = async_db_session
    name, wkt, width, center, _ = SHAPES[0]
    _, member = await seed(db, test_organization, test_user, name, wkt, width, center)
    mid = member.id
    payload = {"type": "COL", "name": name, "width": 0, "depth": width, "height": 3,
               "pos_x": center, "pos_y": center, "pos_z": 1.5,
               "properties": member.properties}
    response = await client.put(f"/api/members/{mid}", cookies=auth_cookies, json=payload)
    assert response.status_code == 200, response.text
    assert response.json()["input_status"]["missing_fields"] == ["width"]
    payload.update(width=width, confirm_input=True)
    response = await client.put(f"/api/members/{mid}", cookies=auth_cookies, json=payload)
    assert response.status_code == 200, response.text
    assert response.json()["input_status"]["is_confirmed"] is True
    assert (await db.execute(text(
        "SELECT ST_Equals(geometry, ST_GeomFromText(:shape, 0)) FROM members WHERE id=:id"
    ), {"id": mid, "shape": wkt})).scalar_one() is True
