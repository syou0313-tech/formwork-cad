"""取込の座標解決は新規部材だけ。既存確定値や別階を移動しない。"""
from uuid import uuid4

import pytest
from sqlalchemy import select

from src.db.models import Floor, Member, Project
from src.services.coordinate_resolver_service import CoordinateResolverService
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2


async def test_resolver_preserves_all_locked_confirmed_and_deleted_members(
        async_db_session, test_organization, test_user):
    db = async_db_session
    project = Project(id=uuid4(), organization_id=test_organization.id, name="座標保護・合成",
                      created_by=test_user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    db.add_all([project, floor])
    protected = [Member(id=uuid4(), floor_id=floor.id, name=name, type="COL",
                        width=.6, depth=.6, height=3, pos_x=20, pos_y=30,
                        relative_x=1, relative_y=2, is_anchor=(name == "anchor"), **flags)
                 for name, flags in [
                     ("manual", {"is_locked": True}),
                     ("approval", {"is_locked_by_approval": True}),
                     ("confirmed", {"is_confirmed": True}),
                     ("deleted", {"is_deleted": True}),
                     ("anchor", {"is_locked": True}),
                 ]]
    db.add_all(protected)
    await db.commit()
    pid, ids = project.id, [m.id for m in protected]
    await CoordinateResolverService.resolve_coordinates(db, pid)
    db.expire_all()
    rows = (await db.execute(select(Member).where(Member.id.in_(ids)))).scalars().all()
    assert all((m.pos_x, m.pos_y, m.relative_x, m.relative_y) == (20, 30, 1, 2) for m in rows)


async def test_import_scope_moves_only_requested_members_in_requested_floor(
        async_db_session, test_organization, test_user):
    db = async_db_session
    project = Project(id=uuid4(), organization_id=test_organization.id, name="座標対象・合成",
                      created_by=test_user.id)
    floors = [Floor(id=uuid4(), project_id=project.id, name=f"{i+1}F", elevation=i*3)
              for i in range(2)]
    db.add_all([project, *floors])
    rows = [Member(id=uuid4(), floor_id=floors[f].id, name=name, type="COL",
                   width=.6, depth=.6, height=3, pos_x=20, pos_y=30,
                   relative_x=1, relative_y=2, is_anchor=(name == "new-anchor"))
            for name, f in [("new-anchor", 0), ("new", 0), ("existing", 0), ("other-floor", 1)]]
    db.add_all(rows)
    await db.commit()
    pid, fid = project.id, floors[0].id
    ids = {m.name: m.id for m in rows}
    await CoordinateResolverService.resolve_coordinates(
        db, pid, member_ids=[ids["new-anchor"], ids["new"], ids["other-floor"]], floor_id=fid)
    db.expire_all()
    actual = {m.name: (m.pos_x, m.pos_y) for m in
              (await db.execute(select(Member).where(Member.id.in_(ids.values())))).scalars().all()}
    assert actual == {"new-anchor": (0, 0), "new": (1, 2),
                      "existing": (20, 30), "other-floor": (20, 30)}


async def test_recalculation_uses_saved_positions_and_preserves_locked_quantity(
        async_db_session, test_organization, test_user):
    db = async_db_session
    project = Project(id=uuid4(), organization_id=test_organization.id, name="再計算位置・合成",
                      created_by=test_user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    db.add_all([project, floor])
    anchor = Member(id=uuid4(), floor_id=floor.id, name="locked-anchor", type="COL",
                    width=.6, depth=.6, height=3, pos_x=20, pos_y=30, pos_z=1.5,
                    relative_x=0, relative_y=0, is_anchor=True, is_locked=True,
                    formwork_area=17.0, formwork_area_sfcgal=17.0)
    edited = Member(id=uuid4(), floor_id=floor.id, name="edited", type="COL",
                    width=.6, depth=.6, height=3, pos_x=10, pos_y=30, pos_z=1.5,
                    relative_x=0, relative_y=0, is_anchor=False)
    db.add_all([anchor, edited])
    await db.commit()
    pid, aid, eid = project.id, anchor.id, edited.id
    await SpatialCalculationServiceV2.run_full_pipeline(db, pid)
    db.expire_all()
    rows = {m.id: m for m in (await db.execute(select(Member).where(
        Member.id.in_([aid, eid])))).scalars().all()}
    assert (rows[aid].pos_x, rows[aid].pos_y) == (20, 30)
    assert (rows[eid].pos_x, rows[eid].pos_y) == (10, 30)
    assert rows[aid].formwork_area == 17.0
    assert rows[aid].formwork_area_sfcgal == 17.0
    # 独立柱0.6×0.6、高さ3mの側面。元位置にあれば他柱と接触しない。
    assert rows[eid].formwork_area_sfcgal == pytest.approx((.6 + .6) * 2 * 3)
