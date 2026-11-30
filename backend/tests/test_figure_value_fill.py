"""計算の入口で、図ごとの読みの壁の厚さを部材の値へ渡す（services/figure_value_fill.py・板 T-M0・ER-DRW-44・2026-12-01）

固定する仕様:
- 取込の値が既定（仮）の壁は、階まで合う導出の図の厚さに置き換わり、平面の形が芯を変えない厚さの箱に作り直され、
  値の契約が「導出・出どころは図の頁」になる。前の値は properties に残る。2 回目は何も変えない
- 取込の値が読み（stated）で図と違う壁は、値を変えず、ai_extracted に食い違いの読みが付く。図が合うようになれば外れる
- 計算の入口（run_full_pipeline）で当たる
- 承認済みの案件は変えない
"""
from uuid import uuid4

from geoalchemy2.shape import to_shape
from sqlalchemy import select

from src.db.models import Floor, Member, Project
from src.services.figure_value_fill import FILL_KEY, apply_figure_values
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial


def _settings(floor_id, thickness_mm):
    shape = {"grid": "Y2", "shape_id": "s1", "kind": "wall", "figure_title": "A-A 断面図", "state": "derived",
             "thickness_mm": thickness_mm, "evidence": {"page": 7, "page_bbox": [100.0, 50.0, 200.0, 150.0]}}
    return {"section_readings": [{"drawing_id": str(uuid4()), "floor_id": str(floor_id), "page": 7,
                                  "page_size": [1000.0, 500.0], "candidates": [shape], "questions": []}]}


def _contract(state, value):
    extra = {"default_name": "既定の厚さ"} if state == "default" else {}
    return {"value_contract": {"version": 1, "fields": {
        "depth": {"field": "depth", "unit": "m", "state": state, "value": value, **extra}}}}


def _wall(floor, depth, state):
    return Member(id=uuid4(), floor_id=floor.id, type="WAL", name="W", width=6.0, depth=depth, height=2.8,
                  pos_x=3.0, pos_y=1.0, pos_z=1.4, is_confirmed=True, properties=_contract(state, depth),
                  ai_extracted={"input_evidence": {"placement": {"direction": "X", "grid_y": "Y2"}}})


async def _project(db, organization, user):
    project = Project(id=uuid4(), name="図の厚さ", organization_id=organization.id, created_by=user.id, settings={})
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    db.add_all([project, floor])
    await db.flush()
    return project, floor


async def _load(db, member_id):
    return (await db.execute(select(Member).where(Member.id == member_id)
                             .execution_options(populate_existing=True))).scalar_one()


async def test_default_thickness_is_replaced_and_differing_read_value_goes_to_the_check(
        async_db_session, test_organization, test_user):
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user)
    project.settings = _settings(floor.id, 200)
    defaulted, read = _wall(floor, 0.15, "default"), _wall(floor, 0.25, "stated")
    db.add_all([defaulted, read])
    await db.commit()
    await Spatial.generate_polygons_from_params(db, project.id)
    await db.commit()

    result = await apply_figure_values(db, project.id)
    await db.commit()
    assert (result["filled"], result["conflicts"], result["skipped_shape"]) == (1, 1, 0)

    filled = await _load(db, defaulted.id)
    assert filled.depth == 0.2 and filled.width == 6.0
    minx, miny, maxx, maxy = to_shape(filled.geometry).bounds
    assert (round(minx, 6), round(miny, 6), round(maxx, 6), round(maxy, 6)) == (0.0, 0.9, 6.0, 1.1)
    contract = filled.properties["value_contract"]["fields"]["depth"]
    assert (contract["state"], contract["value"], contract["source"]["page"]) == ("derived", 0.2, 7)
    assert filled.properties[FILL_KEY]["depth"]["previous"] == 0.15
    assert "figure_reading" not in (filled.ai_extracted or {})

    held = await _load(db, read.id)
    assert held.depth == 0.25
    assert held.ai_extracted["figure_reading"]["input_evidence"]["unresolved_fields"] == ["field_readings.depth.conflict"]

    again = await apply_figure_values(db, project.id)
    assert again["changed"] is False and again["filled"] == 0

    # 図が読みと合うようになれば、食い違いは外れる
    project.settings = _settings(floor.id, 250)
    await db.commit()
    cleared = await apply_figure_values(db, project.id)
    await db.commit()
    assert cleared["cleared"] == 1
    assert "figure_reading" not in ((await _load(db, read.id)).ai_extracted or {})


async def test_calculation_entry_applies_it_and_approved_projects_do_not_change(
        async_db_session, test_organization, test_user):
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user)
    project.settings = _settings(floor.id, 200)
    wall = _wall(floor, 0.15, "default")
    db.add(wall)
    await db.commit()
    await Spatial.run_full_pipeline(db, project.id)
    await db.commit()
    assert (await _load(db, wall.id)).depth == 0.2

    other, other_floor = await _project(db, test_organization, test_user)
    other.settings = {**_settings(other_floor.id, 200), "status": "approved"}
    kept = _wall(other_floor, 0.15, "default")
    db.add(kept)
    await db.commit()
    assert (await apply_figure_values(db, other.id))["status"] == "approved"
    assert (await _load(db, kept.id)).depth == 0.15
