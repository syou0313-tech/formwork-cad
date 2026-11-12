"""面分割・接続状態に依存しない、開口付き箱形壁の計測契約。"""
from math import pi, sin
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.db.queries import spatial_queries as sq
from src.db.models import Member
from src.services.calculation_constants import CalculationMode
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial
from test_opening_reveal_acceptance import wall_case, _opening, _calculate


async def _helpers(db):
    await db.execute(sq.CREATE_PLANAR_FACE_METRICS_FUNC)
    await db.execute(sq.CREATE_WALL_PLANAR_FACES_FUNC)


@pytest.mark.parametrize("plane", ["xy", "xz", "yz", "slope"])
async def test_planar_union_preserves_holes_and_surface_area(async_db_session, plane):
    db = async_db_session
    await _helpers(db)
    surface = "ST_GeomFromText('POLYGON Z ((0 0 0,4 0 0,4 3 0,0 3 0,0 0 0),(1 1 0,1 2 0,2 2 0,2 1 0,1 1 0))')"
    transform = {
        "xy": surface,
        "xz": f"ST_Affine({surface},1,0,0,0,0,1,0,1,0,0,0,0)",
        "yz": f"ST_Affine({surface},0,0,1,1,0,0,0,1,0,0,0,0)",
        "slope": f"ST_Affine({surface},1,0,0,0,1,0,1,0,1,0,0,0)",
    }[plane]
    rows = (await db.execute(text(f"""
        SELECT face_area, ST_NumInteriorRings(face_geom) holes
        FROM pg_temp.wall_planar_faces(ST_Tesselate({transform}),
            ST_Extrude(ST_MakeEnvelope(0,0,4,3,0),0,0,1))
    """))).all()
    assert len(rows) == 1
    assert rows[0].holes == 1
    assert rows[0].face_area == pytest.approx(11 * (2**.5 if plane == "slope" else 1), abs=1e-10)


async def test_close_parallel_planes_and_disconnected_regions_are_not_filled(async_db_session):
    db = async_db_session
    await _helpers(db)
    values = (await db.execute(text("""
        WITH patch AS (SELECT ST_Force3D(ST_MakeEnvelope(0,0,.001,.001,0)) g)
        SELECT face_area FROM patch CROSS JOIN LATERAL pg_temp.wall_planar_faces(
            ST_Collect(ARRAY[g,ST_Translate(g,0,0,.00001),ST_Translate(g,.002,0,0)]),
            ST_Extrude(ST_MakeEnvelope(0,0,1,1,0),0,0,1))
    """))).scalars().all()
    assert values == pytest.approx([1e-6] * 3, abs=1e-12)


@pytest.mark.parametrize('sloped', [False, True])
async def test_planes_closer_than_numeric_tolerance_do_not_merge(async_db_session, sloped):
    db = async_db_session
    await _helpers(db)
    face = "ST_Force3D(ST_MakeEnvelope(0,0,1,1,0))"
    if sloped:
        face = f"ST_Affine({face},1,0,0,0,1,0,1,0,1,0,0,0)"
    areas = (await db.execute(text(f"""
        WITH patch AS (SELECT {face} g)
        SELECT face_area FROM patch CROSS JOIN LATERAL pg_temp.wall_planar_faces(
            ST_Collect(g,ST_Translate(g,0,0,1e-10)),
            ST_Extrude(ST_MakeEnvelope(0,0,1,1,0),0,0,1))
    """))).scalars().all()
    assert len(areas) == 2
    assert areas == pytest.approx([2**.5 if sloped else 1] * 2, abs=1e-10)


async def test_opposite_faces_remain_separate_while_same_direction_duplicates_merge(async_db_session):
    db = async_db_session
    await _helpers(db)
    rows = (await db.execute(text("""
        WITH patch AS (SELECT ST_GeomFromText('POLYGON Z ((0 0 0,1 0 1,1 1 1,0 1 0,0 0 0))') g)
        SELECT face_area FROM patch CROSS JOIN LATERAL pg_temp.wall_planar_faces(
            ST_Collect(ARRAY[g,ST_Reverse(g),ST_Tesselate(g)]),
            ST_Extrude(ST_MakeEnvelope(0,0,1,1,0),0,0,1))
    """))).scalars().all()
    assert rows == pytest.approx([2**.5, 2**.5], abs=1e-10)


@pytest.mark.parametrize("wkt", [
    'POLYGON Z ((0 0 0,1 0 0,1 1 .01,0 1 0,0 0 0))',
    'POLYGON Z ((0 0 0,1 1 0,1 0 0,0 1 0,0 0 0))',
    'POLYGON Z ((0 0 0,1 0 0,2 0 0,0 0 0))',
])
async def test_invalid_planar_regions_fail_instead_of_becoming_zero(async_db_session, wkt):
    db = async_db_session
    await _helpers(db)
    with pytest.raises(Exception, match='Wall calculation face'):
        await db.execute(text('SELECT * FROM pg_temp.planar_face_metrics(ST_GeomFromText(:wkt))'), {'wkt': wkt})
    await db.rollback()


async def _net_raw(db, project, floor_id):
    areas, _ = await Spatial.compute_formwork_breakdown(db, project.id, CalculationMode.NET)
    rows = (await db.execute(sq.CALC_FACE_CONTACTS_ONE_FLOOR, {
        "project_id": str(project.id), "floor_id": str(floor_id), "include_mlit_contacts": False,
    })).all()
    return areas, sum(row.face_area for row in rows)


@pytest.mark.parametrize("diameter", [.06, .03, .01, .001])
async def test_micro_opening_quantity_survives_partition_save_and_reconnection(
    async_db_session, wall_case, diameter,
):
    db = async_db_session
    project, wall = wall_case
    pid, mid, fid = project.id, wall.id, wall.floor_id
    await _opening(db, wall, diameter, diameter, x=2.8, z=.9, circle=True)
    await db.execute(text("SET statement_timeout='60s'"))
    standard, _ = await _calculate(db, project)
    assert standard[mid] == 31.2
    polygon_area = 128 * (diameter / 2)**2 * sin(2*pi/128) / 2
    polygon_perimeter = 128 * diameter * sin(pi/128)
    expected = 31.2 - 2*polygon_area + .2*polygon_perimeter*92/128
    initial, raw = await _net_raw(db, project, fid)
    assert raw == pytest.approx(expected, abs=1e-8)
    # 同じ各三角形を重心で3分割する。形状を変えず、微小片の数だけを増やす。
    await db.execute(text("""
        WITH triangles AS (
            SELECT d.geom g FROM members m CROSS JOIN LATERAL ST_Dump(m.net_geometry) d WHERE m.id=:mid
        ), points AS (
            SELECT ST_PointN(ST_ExteriorRing(g),1) a,ST_PointN(ST_ExteriorRing(g),2) b,
                   ST_PointN(ST_ExteriorRing(g),3) c FROM triangles
        ), centers AS (
            SELECT *,ST_MakePoint((ST_X(a)+ST_X(b)+ST_X(c))/3,
                (ST_Y(a)+ST_Y(b)+ST_Y(c))/3,(ST_Z(a)+ST_Z(b)+ST_Z(c))/3) p FROM points
        ), split AS (
            SELECT ST_MakePolygon(ST_MakeLine(ring)) g FROM centers CROSS JOIN LATERAL
                (VALUES (ARRAY[a,b,p,a]),(ARRAY[b,c,p,b]),(ARRAY[c,a,p,c])) v(ring)
        ), merged AS (
            SELECT ST_MakeSolid(ST_GeomFromText('POLYHEDRALSURFACE Z (' ||
                string_agg(substring(ST_AsText(g,17) from '\\(.*'),',') || ')')) g FROM split
        ) UPDATE members SET net_geometry=merged.g FROM merged WHERE id=:mid
    """), {"mid": mid})
    partitioned, raw = await _net_raw(db, project, fid)
    assert raw == pytest.approx(expected, abs=1e-8)
    assert partitioned[mid] == initial[mid]
    # 保存BはSTANDARD専用。NETは同じ保存形状を読む比較値として再検証する。
    await Spatial.calculate_formwork_areas(db, pid)
    saved = (await db.execute(text("SELECT formwork_area_sfcgal FROM members WHERE id=:mid"), {"mid": mid})).scalar_one()
    assert saved == standard[mid] == 31.2
    await db.commit()
    first_pid = (await db.execute(text("SELECT pg_backend_pid()"))).scalar_one()
    fresh_engine = create_async_engine(db.bind.url)
    try:
        async with async_sessionmaker(fresh_engine, expire_on_commit=False)() as fresh:
            assert (await fresh.execute(text("SELECT pg_backend_pid()"))).scalar_one() != first_pid
            assert (await fresh.execute(text("SELECT to_regclass('pg_temp.wall_prism_results') IS NULL"))).scalar_one()
            reread, raw = await _net_raw(fresh, project, fid)
            assert raw == pytest.approx(expected, abs=1e-8)
            assert reread[mid] == initial[mid]
            assert (await fresh.execute(text("SELECT formwork_area_sfcgal FROM members WHERE id=:mid"), {"mid": mid})).scalar_one() == saved
    finally:
        await fresh_engine.dispose()


async def test_legacy_3d_difference_and_prism_have_equal_micro_quantity(async_db_session, wall_case):
    db = async_db_session
    project, wall = wall_case
    await _opening(db, wall, .06, .06, x=2.8, z=.9, circle=True)
    await _calculate(db, project)
    fast, fast_raw = await _net_raw(db, project, wall.floor_id)
    await db.execute(text("SET statement_timeout='90s'"))
    await db.execute(text("""
        UPDATE members SET net_geometry=(SELECT ST_3DDifference(ST_MakeSolid(m.solid_geometry),ST_MakeSolid(o.geometry))
        FROM members m JOIN openings o ON o.member_id=m.id WHERE m.id=:mid) WHERE id=:mid
    """), {"mid": wall.id})
    legacy, legacy_raw = await _net_raw(db, project, wall.floor_id)
    assert legacy_raw == pytest.approx(fast_raw, abs=1e-8)
    assert legacy[wall.id] == fast[wall.id] == 31.22


async def test_normalized_net_contacts_deduct_union_and_keep_the_opening_hole(async_db_session, wall_case):
    db = async_db_session
    project, wall = wall_case
    await _opening(db, wall, .06, .06, x=2.8, z=.9, circle=True)
    columns = [Member(id=uuid4(), floor_id=wall.floor_id, name=f'C{i}', type='COL',
        width=right-left, depth=1.2, height=3, pos_x=(left+right)/2, pos_y=.7, pos_z=1.5)
        for i, (left, right) in enumerate(((0, 3), (1, 4)))]
    db.add_all(columns)
    await db.commit()
    await _calculate(db, project)
    areas, breakdown = await Spatial.compute_formwork_breakdown(db, project.id, CalculationMode.NET)
    # 両柱とも開口全体を覆う。和集合の幅4mだけを1回引き、穴分は引かない。
    opening_area = 128*.03**2*sin(2*pi/128)/2
    perimeter = 128*.06*sin(pi/128)
    expected_contact = 12-opening_area
    expected_net = 31.2-2*opening_area+.2*perimeter*92/128-expected_contact
    assert areas[wall.id] == round(expected_net, 2)
    bd = breakdown[str(wall.id)]
    assert bd['face_measurement'] == 'coplanar_wall_region'
    assert bd['contact_deduction'] == round(expected_contact, 2)
    assert bd['overlap_removed_amount'] > 5


async def test_input_review_survives_successful_b_calculation_until_confirmation(async_db_session, wall_case):
    db = async_db_session
    project, wall = wall_case
    wall.ai_extracted = {'input_review_reason': '同位置の寸法矛盾を確認してください'}
    wall.needs_review = True
    wall.review_reason = 'old diagnostic'
    await db.commit()
    await _calculate(db, project)
    await Spatial.calculate_formwork_areas(db, project.id)
    await db.refresh(wall)
    assert wall.needs_review
    assert wall.review_reason == wall.ai_extracted['input_review_reason']
    wall.is_confirmed = True
    await db.commit()
    await Spatial.calculate_formwork_areas(db, project.id)
    await db.refresh(wall)
    assert not wall.needs_review
    assert wall.review_reason is None


async def test_normalization_does_not_expand_to_rotated_or_unopened_walls(async_db_session, wall_case):
    db = async_db_session
    project, wall = wall_case
    _, unopened = await _calculate(db, project)
    assert unopened[str(wall.id)]['face_measurement'] == 'mesh_faces'
    await _opening(db, wall, .03, .03, x=2.8, z=.9, circle=True)
    await _calculate(db, project)
    await db.execute(text("""
        UPDATE members SET solid_geometry=ST_RotateZ(solid_geometry,.2),
            net_geometry=ST_RotateZ(net_geometry,.2) WHERE id=:mid
    """), {'mid': wall.id})
    await db.execute(text('UPDATE openings SET geometry=ST_RotateZ(geometry,.2) WHERE member_id=:mid'), {'mid': wall.id})
    _, rotated = await Spatial.compute_formwork_breakdown(db, project.id, CalculationMode.NET)
    assert rotated[str(wall.id)]['face_measurement'] == 'mesh_faces'


@pytest.mark.parametrize('elevation', [0, 9])
async def test_cavity_normal_and_contact_are_invariant_under_floor_translation(async_db_session, elevation):
    db = async_db_session
    await _helpers(db)
    await db.execute(sq.CREATE_IS_AXIS_BOX_FUNC)
    await db.execute(sq.CREATE_WALL_OPENING_DIFF_FUNC)
    await db.execute(sq.CREATE_PLANAR_CONTACT_AREA_FUNC)
    value = (await db.execute(text("""
        WITH source AS (
            SELECT ST_Translate(ST_Extrude(ST_MakeEnvelope(0,-.1,5,.1,0),0,0,3),0,0,:z) wall,
                ST_Translate(ST_Extrude(ST_MakeEnvelope(2,-.5,3,.5,0),0,0,2),0,0,:z+.5) opening,
                ST_Translate(ST_Extrude(ST_MakeEnvelope(2.5,-.1,3,.1,0),0,0,1),0,0,:z+1) contact
        ), calculated AS (
            SELECT w.*,source.contact FROM source CROSS JOIN LATERAL pg_temp.wall_planar_faces(
                pg_temp.subtract_wall_openings(wall,ARRAY[opening]),wall) w
        ) SELECT ST_X(outward_normal) nx, ST_Z(outward_normal) nz, face_area,
            pg_temp.safe_planar_contact_area(face_geom,ST_X(outward_normal),ST_Y(outward_normal),
                ST_Z(outward_normal),contact) contact_area FROM calculated
        WHERE ST_XMin(face_geom)=3 AND ST_XMax(face_geom)=3
    """), {'z': elevation})).one()
    # 右側の空洞面は-Xが外向き。柱は空洞側へ押した（0.25mm・2026-11-12 まで 1mm）領域にだけある。
    # SFCGAL の 3D の交わりは三角形に分けて面積を足すので、0.25mm の押し出しで 0.199975 と 2.5e-5㎡ 小さく出る
    # （高速の経路との差の記録 1.76e-5㎡ と同じ種類の誤差。数量は 0.01㎡ で丸める）
    assert value.nx == pytest.approx(-1)
    assert value.nz == pytest.approx(0)
    assert value.face_area == pytest.approx(.4)
    assert value.contact_area == pytest.approx(.2, abs=1e-4)


async def test_concave_ring_normal_follows_whole_exterior_orientation(async_db_session):
    db = async_db_session
    await _helpers(db)
    # 外周符号面積+69.635に対し、最大fan外積は-61.88。最大の一片だけでは逆を向く。
    values = (await db.execute(text("""
        WITH patch AS (SELECT ST_GeomFromText('POLYGON Z ((6.9 -5 0,4.3 0 0,1.3 .9 0,1 3 0,
            -1.3 4.1 0,-1.1 .8 0,-8.2 0 0,-6 -4.3 0,-3 -9.1 0,.5 -1.4 0,6.9 -5 0))') g)
        SELECT ST_Z(m.normal) nz,m.area FROM patch CROSS JOIN LATERAL pg_temp.planar_face_metrics(g)m
        UNION ALL SELECT ST_Z(m.normal),m.area FROM patch CROSS JOIN LATERAL pg_temp.planar_face_metrics(ST_Reverse(g))m
    """))).all()
    assert [r.nz for r in values] == pytest.approx([1, -1])
    assert [r.area for r in values] == pytest.approx([69.635, 69.635])


async def test_bare_triangle_uses_all_points(async_db_session):
    db = async_db_session
    await _helpers(db)
    value = (await db.execute(text("""
        SELECT ST_Z(normal) nz,area FROM pg_temp.planar_face_metrics(
            ST_GeomFromText('TRIANGLE Z ((0 0 0,2 0 0,0 1 0,0 0 0))'))
    """))).one()
    assert value.nz == pytest.approx(1)
    assert value.area == pytest.approx(1)


async def test_thousands_of_coplanar_fragments_stay_flat(async_db_session):
    db = async_db_session
    await _helpers(db)
    # 1,600片を逐次Collectしても入れ子の深さを増やさず同じ1m²を返す。
    rows = (await db.execute(text("""
        WITH mesh AS (SELECT ST_Collect(ST_Force3D(ST_MakeEnvelope(x/40.0,y/40.0,
            (x+1)/40.0,(y+1)/40.0,0))) g FROM generate_series(0,39)x CROSS JOIN generate_series(0,39)y)
        SELECT face_area FROM mesh CROSS JOIN LATERAL pg_temp.wall_planar_faces(g,NULL)
    """))).scalars().all()
    assert rows == pytest.approx([1])
