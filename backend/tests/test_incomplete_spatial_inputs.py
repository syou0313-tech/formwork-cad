"""不足候補の仮立体/過去立体が、正常部材の数量を削らない。"""
from uuid import uuid4
import hashlib

import pytest
from sqlalchemy import text

from src.db.models import Floor, Member, Project
from src.db.queries import spatial_queries as sq
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial


@pytest.mark.parametrize("missing,value,method", [
    ("height", 0, "batch"), ("height", None, "batch"),
    ("width", 0, "batch"), ("depth", 0, "batch"),
    ("height", 0, "legacy"),
])
async def test_incomplete_member_cannot_carve_or_contact_complete_wall(
    async_db_session, test_organization, test_user, missing, value, method,
):
    db = async_db_session
    project = Project(id=uuid4(), name="incomplete geometry", created_by=test_user.id,
                      organization_id=test_organization.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    wall = Member(id=uuid4(), floor_id=floor.id, type="WAL", name="complete wall",
                  width=5, depth=.2, height=3, pos_x=0, pos_y=0, pos_z=1.5,
                  geometry="POLYGON((-2.5 -.1,2.5 -.1,2.5 .1,-2.5 .1,-2.5 -.1))")
    candidate = Member(id=uuid4(), floor_id=floor.id, type="COL", name="candidate",
                       width=1, depth=1, height=3, pos_x=0, pos_y=.6, pos_z=1.5,
                       is_locked=True, formwork_area=77,
                       geometry="POLYGON((-.5 .1,.5 .1,.5 1.1,-.5 1.1,-.5 .1))")
    db.add_all([project, floor, wall, candidate])
    await db.commit()
    pid, wid, cid = project.id, wall.id, candidate.id
    await Spatial.generate_solids(db, pid)
    # 旧計算済み立体を残したまま寸法が消えた、という保存状態も扱う。
    await db.execute(text(f"UPDATE members SET {missing}=:value, geometry_hash='old' WHERE id=:id"),
                     {"value": value, "id": cid})
    await db.execute(text("UPDATE members SET net_geometry=solid_geometry WHERE floor_id=:id"),
                     {"id": floor.id})
    # 読取NETの直接呼出しでも、不足部材を相手にしない。
    direct = await Spatial.compute_formwork_areas(db, pid)
    assert str(cid) not in {str(k) for k in direct}
    assert direct[wid] == pytest.approx(31.2)
    calculate = Spatial.calculate_net_geometries_batch if method == "batch" else Spatial.calculate_net_geometries_optimized
    await calculate(db, pid)
    saved = (await db.execute(text("""SELECT solid_geometry IS NULL AS no_solid,
        net_geometry IS NULL AS no_net, geometry_hash, formwork_area FROM members WHERE id=:id"""),
                             {"id": cid})).one()
    assert saved.no_solid and saved.no_net and saved.geometry_hash is None
    assert saved.formwork_area == 77  # ロックした入力数量は勝手に書き換えない。
    assert (await db.execute(text("SELECT ST_Volume(net_geometry) FROM members WHERE id=:id"),
                             {"id": wid})).scalar_one() == pytest.approx(3.0)
    await Spatial.generate_solids(db, pid)
    assert (await db.execute(text("SELECT solid_geometry IS NULL FROM members WHERE id=:id"),
                             {"id": cid})).scalar_one()
    await db.execute(sq.UPDATE_GEOMETRY_HASHES, {"project_id":pid})
    assert (await db.execute(text("SELECT geometry_hash IS NULL FROM members WHERE id=:id"),
                             {"id":cid})).scalar_one()
    # 実寸法が与えられた後だけ、1×3=3m²の外接柱が壁面から控除される。
    corrected = 3 if missing == "height" else 1
    await db.execute(text(f"UPDATE members SET {missing}=:value WHERE id=:id"),
                     {"value": corrected, "id": cid})
    await Spatial.generate_solids(db, pid)
    await calculate(db, pid)
    assert (await Spatial.compute_formwork_areas(db, pid))[wid] == pytest.approx(28.2)
    assert (await db.execute(text("SELECT ST_Volume(net_geometry) FROM members WHERE id=:id"),
                             {"id": wid})).scalar_one() == pytest.approx(3.0)


@pytest.mark.parametrize("interior", [True, False])
async def test_general_boolean_split_requires_explicit_scope_review_but_boundary_contact_does_not(
    async_db_session, test_organization, test_user, interior,
):
    from src.services.calculation_scope_review import project_calculation_scope
    db = async_db_session
    project = Project(id=uuid4(), name="boolean review", created_by=test_user.id,
                      organization_id=test_organization.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    wall = Member(id=uuid4(), floor_id=floor.id, type="WAL", name="wall",
                  width=5, depth=.2, height=3, pos_x=0, pos_y=0, pos_z=1.5,
                  is_confirmed=True, concrete_volume=3,
                  geometry="POLYGON((-2.5 -.1,2.5 -.1,2.5 .1,-2.5 .1,-2.5 -.1))")
    column = Member(id=uuid4(), floor_id=floor.id, type="COL", name="C-split",
                    width=1, depth=1, height=3, pos_x=0, pos_y=0 if interior else .6,
                    pos_z=1.5, is_confirmed=True, concrete_volume=3)
    db.add_all([project, floor, wall, column])
    await db.commit()
    pid, wid = project.id, wall.id
    await Spatial.generate_polygons_from_params(db, pid)
    await Spatial.generate_solids(db, pid)
    await Spatial.calculate_net_geometries_batch(db, pid)
    await Spatial.calculate_formwork_areas(db, pid)
    scope = await project_calculation_scope(db, project)
    issues = [i for i in scope["issues"] if i["code"] == "GENERAL_BOOLEAN_OVERLAP"]
    if interior:
        # 分断した閉殻も保存する。独立式は3-.6=2.4m³。
        volume = (await db.execute(text("SELECT ST_Volume(net_geometry) FROM members WHERE id=:id"),
                                  {"id":wid})).scalar_one()
        assert volume == pytest.approx(2.4)
        assert any(i["member_id"] == str(wid) and i["level"] == "review"
                   and "C-split" in i["hint_ja"] for i in issues)
        assert scope["summary"]["requires_scope_review"]
    else:
        assert not issues


async def test_previous_algorithm_cache_cannot_keep_quantity_carved_by_a_placeholder(
    async_db_session, test_organization, test_user,
):
    from src.db.geometry_hash import geometry_hash_canonical, GEOMETRY_ALGORITHM_VERSION
    from src.services.calculation_scope_review import project_calculation_scope
    db = async_db_session
    project = Project(id=uuid4(), name="cache generation", created_by=test_user.id,
                      organization_id=test_organization.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    wall = Member(id=uuid4(), floor_id=floor.id, type="WAL", name="old cached wall",
                  width=5, depth=.2, height=3, pos_x=0, pos_y=0, pos_z=1.5,
                  formwork_area_sfcgal=28.2, formwork_area=31.2, concrete_volume=3,
                  is_confirmed=True)
    db.add_all([project, floor, wall])
    await db.commit()
    pid, wid = project.id, wall.id
    await Spatial.generate_polygons_from_params(db, pid)
    await Spatial.generate_solids(db, pid)
    canonical = geometry_hash_canonical(width=5, depth=.2, height=3, pos_x=0,
        pos_y=0, pos_z=1.5, floor_elevation=0, member_type="WAL")
    old = canonical.replace(GEOMETRY_ALGORITHM_VERSION, "geometry-v7-stable-faces-reviewed-input", 1)
    await db.execute(text("UPDATE members SET geometry_hash=:hash WHERE id=:id"),
                     {"hash":hashlib.sha256(old.encode()).hexdigest(), "id":wid})
    scope = await project_calculation_scope(db, project)
    assert "CALCULATION_VERSION_CHANGED" in {i["code"] for i in scope["issues"]}
    changed = [r.id for r in (await db.execute(sq.FIND_CHANGED_MEMBERS, {"project_id":pid})).all()]
    assert wid in changed
    rebuilt = await Spatial.run_optimized_pipeline(db, pid, force_recalc=False)
    assert rebuilt["mode"] != "skipped"
    assert (await db.execute(text("SELECT formwork_area_sfcgal FROM members WHERE id=:id"),
                             {"id":wid})).scalar_one() == pytest.approx(31.2)
