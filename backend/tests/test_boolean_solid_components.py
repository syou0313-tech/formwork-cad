"""Independent dimensions exercise real SFCGAL, never previously saved quantities."""
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession,create_async_engine
from sqlalchemy.pool import NullPool

from src.db.models import Floor, Member, Project
from src.db.queries import spatial_queries as sq
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial
from src.services.calculation_constants import CalculationMode


def box(x0, y0, z0, x1, y1, z1):
    return f"ST_Extrude(ST_GeomFromText('POLYGON Z(({x0} {y0} {z0},{x1} {y0} {z0},{x1} {y1} {z0},{x0} {y1} {z0},{x0} {y0} {z0}))'),0,0,{z1-z0})"


@pytest.mark.parametrize("cuts,volume,parts", [
    ([(-.5,-.5,0,.5,.5,3)],2.4,2),
    ([(0,-.5,0,1,.5,3),(1,-.5,0,2,.5,3)],1.8,2),
    ([(-1,-.5,0,0,.5,3),(1,-.5,0,2,.5,3)],1.8,3),
    ([(-.5,-.5,0,.5,.5,3),(-.5,-.5,0,.5,.5,3)],2.4,2),
    ([(-1,-.5,0,1,.5,3),(0,-.5,0,2,.5,3)],1.2,2),
    ([(-3,-1,-1,3,1,4)],0,0),
    ([(-.5,.1,0,.5,1,3)],3,1),
    ([(-.5,-.5,1,.5,.5,2)],2.8,1),
])
async def test_multiple_solid_difference_keeps_volume_after_storage(async_db_session, cuts, volume, parts):
    db=async_db_session
    await db.execute(sq.CREATE_PLANAR_FACE_METRICS_FUNC)
    await db.execute(sq.CREATE_WALL_PLANAR_FACES_FUNC)
    await db.execute(sq.CREATE_SOLID_COMPONENTS_FUNC)
    await db.execute(sq.CREATE_IS_AXIS_BOX_FUNC)
    await db.execute(sq.CREATE_AXIS_BOX_DIFF_FUNC)
    await db.execute(sq.CREATE_ITERATIVE_3D_DIFF_FUNC)
    operands=','.join(box(*c) for c in cuts)
    await db.execute(text('CREATE TEMP TABLE boolean_result (g geometry)'))
    await db.execute(text(f"INSERT INTO boolean_result SELECT pg_temp.iterative_3d_diff({box(-2.5,-.1,0,2.5,.1,3)},ARRAY[{operands}])"))
    row=(await db.execute(text("SELECT ST_Volume(g),ST_IsEmpty(g),CASE WHEN ST_IsEmpty(g) THEN 0 WHEN GeometryType(g)='GEOMETRYCOLLECTION' THEN ST_NumGeometries(g) ELSE 1 END FROM boolean_result"))).one()
    assert row[0]==pytest.approx(volume,abs=1e-9)
    assert row[1] == (volume==0)
    assert row[2]==parts


@pytest.mark.parametrize("operand", ["NULL",box(-.2,-.05,1,.2,.05,2)])
async def test_missing_operand_and_enclosed_inner_shell_raise(async_db_session,operand):
    db=async_db_session
    await db.execute(sq.CREATE_PLANAR_FACE_METRICS_FUNC)
    await db.execute(sq.CREATE_WALL_PLANAR_FACES_FUNC)
    await db.execute(sq.CREATE_SOLID_COMPONENTS_FUNC)
    await db.execute(sq.CREATE_IS_AXIS_BOX_FUNC)
    await db.execute(sq.CREATE_AXIS_BOX_DIFF_FUNC)
    await db.execute(sq.CREATE_ITERATIVE_3D_DIFF_FUNC)
    with pytest.raises(Exception,match="missing|inner shell"):
        async with db.begin_nested():
            await db.execute(text(f"SELECT pg_temp.iterative_3d_diff({box(-2.5,-.1,0,2.5,.1,3)},ARRAY[{operand}]::geometry[])"))


@pytest.mark.parametrize('invalid',[
    f"ST_Reverse({box(0,0,0,1,1,1)})",
    f"ST_Collect({box(0,0,0,1,1,1)},{box(.2,.2,.2,.8,.8,.8)})",
    f"ST_Collect({box(0,0,0,1,1,1)},{box(.5,.5,.5,1.5,1.5,1.5)})",
])
async def test_inward_nested_or_overlapping_shells_are_not_positive_volume(async_db_session,invalid):
    db=async_db_session
    await db.execute(sq.CREATE_SOLID_COMPONENTS_FUNC)
    with pytest.raises(Exception,match='inward|nested|overlapping'):
        async with db.begin_nested():
            await db.execute(text(f'SELECT pg_temp.solid_components({invalid})'))


@pytest.mark.parametrize("method",["batch","legacy","fallback"])
async def test_wall_split_real_service_has_independent_volume(async_db_session,async_db_engine,test_organization,test_user,method):
    db=async_db_session
    project=Project(id=uuid4(),name='split oracle',created_by=test_user.id,organization_id=test_organization.id)
    floor=Floor(id=uuid4(),project_id=project.id,name='1F',elevation=0)
    wall=Member(id=uuid4(),floor_id=floor.id,name='wall',type='WAL',width=5,depth=.2,height=3,pos_x=0,pos_y=0,pos_z=1.5)
    col=Member(id=uuid4(),floor_id=floor.id,name='cut',type='COL',width=1,depth=1,height=3,pos_x=0,pos_y=0,pos_z=1.5)
    db.add_all([project,floor,wall,col]); await db.commit()
    pid,wid=project.id,wall.id
    await Spatial.generate_polygons_from_params(db,pid)
    await Spatial.generate_solids(db,pid)
    if method=='fallback':
        await db.execute(sq.BATCH_INIT_NET_GEOMETRY,{'project_id':pid})
        await Spatial._fallback_diff_by_type(db,pid,'WAL',['COL'])
    else:
        await (Spatial.calculate_net_geometries_batch if method=='batch' else Spatial.calculate_net_geometries_optimized)(db,pid)
    assert (await db.execute(text('SELECT ST_Volume(net_geometry) FROM members WHERE id=:id'),{'id':wid})).scalar_one()==pytest.approx(5*.2*3-1*.2*3)
    verification=await Spatial.verify_calculation(db,pid)
    assert verification.is_valid
    areas=await Spatial.compute_formwork_areas(db,pid,CalculationMode.NET)
    # Two exposed wall sides: (5-1)*3*2. Two outer ends: .2*3*2.
    # Faces against the column are not exposed in NET.
    assert areas[wid]==pytest.approx(25.2)
    source_pid=(await db.execute(text('SELECT pg_backend_pid()'))).scalar_one()
    await db.commit()
    fresh_engine=create_async_engine(async_db_engine.url,poolclass=NullPool)
    try:
        async with AsyncSession(fresh_engine) as fresh:
            assert (await fresh.execute(text('SELECT pg_backend_pid()'))).scalar_one()!=source_pid
            verified=await Spatial.verify_calculation(fresh,pid)
            assert verified.total_net_volume==pytest.approx(2.4+3)
            assert (await Spatial.compute_formwork_areas(fresh,pid,CalculationMode.NET))[wid]==pytest.approx(25.2)
    finally:
        await fresh_engine.dispose()


async def test_disconnected_opening_prism_is_valid_without_temp_proof(async_db_session):
    db=async_db_session
    for helper in [sq.CREATE_IS_AXIS_BOX_FUNC,sq.CREATE_PLANAR_FACE_METRICS_FUNC,sq.CREATE_WALL_PLANAR_FACES_FUNC,sq.CREATE_SOLID_COMPONENTS_FUNC,sq.CREATE_AXIS_BOX_DIFF_FUNC,sq.CREATE_ITERATIVE_3D_DIFF_FUNC,sq.CREATE_WALL_OPENING_DIFF_FUNC]:
        await db.execute(helper)
    await db.execute(text('CREATE TEMP TABLE boolean_result(g geometry)'))
    await db.execute(text(f"INSERT INTO boolean_result SELECT pg_temp.subtract_wall_openings({box(-2.5,-.1,0,2.5,.1,3)},ARRAY[{box(-.5,-.5,0,.5,.5,3)}])"))
    await db.execute(text('DROP TABLE pg_temp.wall_prism_results'))
    assert (await db.execute(text('SELECT ST_Volume(g) FROM boolean_result'))).scalar_one()==pytest.approx(2.4)


async def test_concave_footprint_extrusion_uses_actual_shape_volume(async_db_session,test_organization,test_user):
    db=async_db_session
    project=Project(id=uuid4(),name='two prisms',created_by=test_user.id,organization_id=test_organization.id)
    floor=Floor(id=uuid4(),project_id=project.id,name='1F',elevation=0)
    member=Member(id=uuid4(),floor_id=floor.id,name='L prism',type='WAL',width=3,depth=3,height=2,pos_x=1.5,pos_y=1.5,pos_z=1,
        geometry='POLYGON((0 0,3 0,3 1,1 1,1 3,0 3,0 0))')
    db.add_all([project,floor,member]);await db.commit()
    await Spatial.generate_solids(db,project.id)
    assert (await db.execute(text('SELECT ST_Volume(solid_geometry) FROM members WHERE id=:mid'),{'mid':member.id})).scalar_one()==pytest.approx((3*3-2*2)*2)


@pytest.mark.parametrize('pipeline',['optimized','legacy'])
async def test_inner_shell_failure_cannot_publish_old_b_or_update_hash(async_db_session,test_organization,test_user,pipeline):
    db=async_db_session
    project=Project(id=uuid4(),name='failed solid',created_by=test_user.id,organization_id=test_organization.id)
    floor=Floor(id=uuid4(),project_id=project.id,name='1F',elevation=0)
    wall=Member(id=uuid4(),floor_id=floor.id,name='wall',type='WAL',width=5,depth=.2,height=3,pos_x=0,pos_y=0,pos_z=1.5,
        formwork_area_sfcgal=99,geometry_hash='previous')
    col=Member(id=uuid4(),floor_id=floor.id,name='sealed cut',type='COL',width=.4,depth=.1,height=1,pos_x=0,pos_y=0,pos_z=1.5)
    db.add_all([project,floor,wall,col]);await db.commit()
    pid,wid,cid=project.id,wall.id,col.id
    await Spatial.generate_polygons_from_params(db,pid)
    run=Spatial.run_optimized_pipeline if pipeline=='optimized' else Spatial.run_full_pipeline
    # 2026-11-11: 1 部材の失敗で計算を止めない。失敗した壁だけが「立体計算できなかった部材」になる
    result=await run(db,pid)
    assert [item['id'] for item in result['geometry_failed_members']]==[str(wid)]
    saved=(await db.execute(text('SELECT formwork_area_sfcgal,geometry_hash,net_geometry IS NULL AS no_net,needs_review,review_reason FROM members WHERE id=:id'),{'id':wid})).one()
    assert saved.formwork_area_sfcgal==99
    assert saved.geometry_hash is None
    assert saved.no_net and saved.needs_review and saved.review_reason==sq.GEOMETRY_FAILED_REVIEW_REASON
    reasons=(await db.execute(text('SELECT calculation_type FROM calculation_reasons WHERE member_id=:id'),{'id':wid})).scalars().all()
    assert reasons.count('formwork_b_error')==1 and 'formwork_b' not in reasons
    assert (await db.execute(text('SELECT calculation_stale_at IS NOT NULL FROM projects WHERE id=:id'),{'id':pid})).scalar_one()
    # ほかの部材（壁の中の柱）は計算されている
    other=(await db.execute(text('SELECT formwork_area_sfcgal,geometry_hash FROM members WHERE id=:id'),{'id':cid})).one()
    assert other.formwork_area_sfcgal is not None and other.geometry_hash is not None
    other_reasons=(await db.execute(text('SELECT calculation_type FROM calculation_reasons WHERE member_id=:id'),{'id':cid})).scalars().all()
    assert 'formwork_b' in other_reasons and 'formwork_b_error' not in other_reasons
    # Correct input to a through cut; success clears only this target's previous B error.
    await db.execute(text('UPDATE members SET depth=1,height=3 WHERE id=:id'),{'id':cid})
    await Spatial.generate_polygons_from_params(db,pid)
    fixed=await Spatial.run_optimized_pipeline(db,pid,force_recalc=True)
    assert fixed['geometry_failed_members']==[] and fixed['cache_ineligible_count']==0
    records=(await db.execute(text('SELECT calculation_type,input_values FROM calculation_reasons WHERE member_id=:id'),{'id':wid})).all()
    assert not any(r.calculation_type=='formwork_b_error' for r in records)
    proof=next(r.input_values for r in records if r.calculation_type=='formwork_b')
    assert proof['gross_solid_volume_m3']==pytest.approx(3)
    assert proof['remaining_volume_before_openings_m3']==pytest.approx(2.76)
    assert proof['member_overlap_removed_volume_m3']==pytest.approx(.24)


@pytest.mark.parametrize('target', ['project', 'writable', 'locked', 'approved'])
async def test_geometry_failure_preserves_locked_and_foreign_cache(async_db_session, test_organization, test_user, target):
    db = async_db_session
    projects = [Project(id=uuid4(), name=name, created_by=test_user.id,
                        organization_id=test_organization.id) for name in ['failed project', 'other project']]
    floors = [Floor(id=uuid4(), project_id=p.id, name='1F', elevation=0) for p in projects]
    members = {
        name: Member(id=uuid4(), floor_id=floors[1 if name == 'foreign' else 0].id,
                     name=name, type='WAL', width=5, depth=.2, height=3,
                     pos_x=0, pos_y=0, pos_z=1.5, geometry_hash='saved-cache',
                     formwork_area_sfcgal=99, is_locked=name == 'locked',
                     is_locked_by_approval=name == 'approved', is_deleted=name == 'deleted')
        for name in ['writable', 'locked', 'approved', 'deleted', 'foreign']
    }
    db.add_all([*projects, *floors, *members.values()])
    await db.commit()
    pid = projects[0].id
    ids = {name: m.id for name, m in members.items()}
    await Spatial._record_geometry_failure(
        db, pid, None if target == 'project' else ids[target], ValueError('invalid closed shell'))
    rows = (await db.execute(text('SELECT id,geometry_hash,formwork_area_sfcgal FROM members WHERE id=ANY(:ids)'),
                             {'ids': list(ids.values())})).all()
    saved = {row.id: row for row in rows}
    affected = {ids['writable']} if target in ('project', 'writable') else set()
    for mid, row in saved.items():
        assert row.geometry_hash == (None if mid in affected else 'saved-cache')
        assert row.formwork_area_sfcgal == 99
    errors = set((await db.execute(text("SELECT member_id FROM calculation_reasons WHERE calculation_type='formwork_b_error'"))).scalars())
    assert errors == affected


async def test_coincident_repeated_cuts_match_exact_box_union(async_db_session):
    db = async_db_session
    for helper in [sq.CREATE_PLANAR_FACE_METRICS_FUNC, sq.CREATE_WALL_PLANAR_FACES_FUNC,
                   sq.CREATE_SOLID_COMPONENTS_FUNC, sq.CREATE_IS_AXIS_BOX_FUNC, sq.CREATE_AXIS_BOX_DIFF_FUNC, sq.CREATE_ITERATIVE_3D_DIFF_FUNC]:
        await db.execute(helper)
    target = box(-.68, -.68, -2.14, .68, .68, -.30)
    cuts = [box(-2.11, -1.41, -3.14, 2.11, 1.41, -2.14),
            box(-.53, 0, -2, .53, 10.525, 0), box(0, -.68, -2, 11, .68, 0)]
    volume = (await db.execute(text(
        f"SELECT ST_Volume(pg_temp.iterative_3d_diff({target},ARRAY[{','.join(cuts)}]))"))).scalar_one()
    # Exact rectangular union: foundation only touches; the two beams overlap.
    expected = 3.403264 - (1.22536 + 1.57216 - .61268)
    assert volume == pytest.approx(expected, abs=1e-12)


@pytest.mark.parametrize('ring', ['0 0 0,1 0 0,0 0 0,0 0 0', '0 0 0,1 0 0,1 0 0,0 0 0'])
async def test_exact_two_point_faces_are_removed_without_changing_the_solid(async_db_session, ring):
    db = async_db_session
    await db.execute(sq.CREATE_SOLID_COMPONENTS_FUNC)
    source = box(0, 0, 0, 1, 1, 1)
    row = (await db.execute(text(f"""WITH s AS (SELECT {source} g), dirty AS (
        SELECT ST_GeomFromText(left(ST_AsText(g,17),length(ST_AsText(g,17))-1)||',(({ring})))') g FROM s)
        SELECT ST_Volume(pg_temp.solid_components(dirty.g)) volume,
            ST_AsEWKB(pg_temp.solid_components(dirty.g))=ST_AsEWKB(ST_MakeSolid(s.g)) same_geometry
        FROM dirty,s"""))).one()
    assert row.volume == pytest.approx(1)
    assert row.same_geometry


async def test_real_tiny_faces_are_preserved_and_bowtie_is_rejected(async_db_session):
    db = async_db_session
    await db.execute(sq.CREATE_SOLID_COMPONENTS_FUNC)
    # All three XYZ points are distinct, even when the surface area is tiny.
    row = (await db.execute(text("""WITH s AS (SELECT ST_Extrude(ST_GeomFromText(
        'POLYGON Z((0 0 0,0.000001 0 0,0 0.000001 0,0 0 0))'),0,0,0.000001) g)
        SELECT ST_Volume(pg_temp.solid_components(g)) volume,
            ST_AsEWKB(pg_temp.solid_components(g))=ST_AsEWKB(ST_MakeSolid(g)) same_geometry FROM s"""))).one()
    assert row.volume == pytest.approx(5e-19, rel=1e-12, abs=0)
    assert row.same_geometry
    with pytest.raises(Exception, match='self intersect|invalid'):
        async with db.begin_nested():
            await db.execute(text("""SELECT pg_temp.solid_components(ST_GeomFromText(
                'POLYHEDRALSURFACE Z(((0 0 0,1 1 0,1 0 0,0 1 0,0 0 0)))'))"""))
