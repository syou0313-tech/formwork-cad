"""開口高速経路の形状不変・適用外退避を、固定した独立形状で検証する。"""
import json
from math import fsum, pi, sin, sqrt
from collections import Counter

import pytest
from sqlalchemy import text

from src.db.queries import spatial_queries as sq
from src.services.calculation_constants import CalculationMode
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial
from test_opening_reveal_acceptance import wall_case, _opening, _calculate


async def _metrics(db, blob):
    faces = (await db.execute(text("SELECT ST_AsGeoJSON((d).geom,15) FROM ST_Dump(ST_GeomFromEWKB(:g)) d"),
                             {"g": blob})).scalars().all()
    areas, volumes, edges = [], [], Counter()
    for face in faces:
        pts = json.loads(face)["coordinates"][0]
        for a,b in zip(pts,pts[1:]):
            endpoints=sorted(tuple(round(x,8) for x in p) for p in (a,b))
            edges[tuple(endpoints)]+=1
        a=pts[0]
        for b,c in zip(pts[1:-1],pts[2:]):
            u=[b[i]-a[i] for i in range(3)]; v=[c[i]-a[i] for i in range(3)]
            cross=[u[1]*v[2]-u[2]*v[1],u[2]*v[0]-u[0]*v[2],u[0]*v[1]-u[1]*v[0]]
            areas.append(sqrt(sum(x*x for x in cross))/2)
            volumes.append(sum(a[i]*cross[i] for i in range(3))/6)
    return fsum(areas), abs(fsum(volumes)), len(faces), edges


@pytest.mark.parametrize("case", ["circle", "mixed", "overlap", "cross-end", "y-wall"])
async def test_exact_prism_boundary_and_saved_mode_quantities(async_db_session, wall_case, case):
    db=async_db_session
    project,wall=wall_case
    if case=="y-wall":
        wall.width=.2; wall.depth=5; wall.pos_x=0; wall.pos_y=2.5
        await db.commit()
    if case in ("circle","mixed"):
        await _opening(db,wall,1.2,1.2,x=.5,circle=True)
        if case=="mixed": await _opening(db,wall,1,1,x=3)
    elif case=="overlap":
        await _opening(db,wall,2,1,x=1)
        await _opening(db,wall,2,1,x=2)
    elif case=="cross-end":
        await _opening(db,wall,2,1,x=4)
    else: await _opening(db,wall,1,2,x=2)
    areas,_=await _calculate(db,project)
    net,_=await Spatial.compute_formwork_breakdown(db,project.id,CalculationMode.NET)
    circle_area=128*.6**2*sin(2*pi/128)/2
    circle_perimeter=256*.6*sin(pi/128)
    # 原外周の総表面33.2㎡。開口は主面2面を減らし見込を足す。
    expectations={
        "circle":(33.2-2*circle_area+circle_perimeter*.2,3-circle_area*.2,28.94,29.48),
        "mixed":(33.2-2*(circle_area+1)+(circle_perimeter+4)*.2,3-(circle_area+1)*.2,26.94,27.88),
        "overlap":(33.2-6+8*.2,2.4,25.2,25.6),
        "cross-end":(33.2-2+.4,2.8,29.0,29.2),
        "y-wall":(33.2-4+6*.2,2.6,27.2,28.0),
    }
    expected_surface,expected_volume,expected_standard,expected_net=expectations[case]
    blob=(await db.execute(text("SELECT ST_AsEWKB(net_geometry) FROM members WHERE id=:mid"),{"mid":wall.id})).scalar_one()
    surface,volume,face_count,edges=await _metrics(db,blob)
    assert surface==pytest.approx(expected_surface,abs=1e-8)
    assert volume==pytest.approx(expected_volume,abs=1e-8)
    assert set(edges.values())=={2}, "生成境界は閉じた2-manifoldでなければならない"
    assert areas[wall.id]==pytest.approx(expected_standard,abs=.01)
    assert net[wall.id]==pytest.approx(expected_net,abs=.01)
    if case=="circle":
        opening_faces=(await db.execute(text("SELECT ST_NumGeometries(geometry) FROM openings WHERE member_id=:mid"),{"mid":wall.id})).scalar_one()
        assert opening_faces==130  # 128周辺面＋2端面。簡略化を禁止。
        assert face_count==528


@pytest.mark.parametrize("case",["non-through","rotated","triangulated-target"])
async def test_ineligible_prisms_return_the_unchanged_3d_fallback(async_db_session,case):
    db=async_db_session
    await db.execute(sq.CREATE_PLANAR_FACE_METRICS_FUNC)
    await db.execute(sq.CREATE_WALL_PLANAR_FACES_FUNC)
    await db.execute(sq.CREATE_SOLID_COMPONENTS_FUNC)
    await db.execute(sq.CREATE_IS_AXIS_BOX_FUNC)
    await db.execute(sq.CREATE_AXIS_BOX_DIFF_FUNC)
    await db.execute(sq.CREATE_ITERATIVE_3D_DIFF_FUNC)
    await db.execute(sq.CREATE_IS_AXIS_BOX_FUNC)
    await db.execute(sq.CREATE_WALL_OPENING_DIFF_FUNC)
    wall="ST_Extrude(ST_MakeEnvelope(0,0,5,.2,0),0,0,3)"
    opening="ST_Translate(ST_Extrude(ST_MakeEnvelope(1,-.5,2,.5,0),0,0,1),0,0,.5)"
    if case=="non-through": opening=opening.replace("1,-.5,2,.5","1,.05,2,.15")
    if case=="rotated":
        wall=f"ST_RotateZ({wall},.2)"; opening=f"ST_RotateZ({opening},.2)"
    if case=="triangulated-target": wall=f"ST_Tesselate({wall})"
    if case=="non-through":
        # A sealed inner shell has the independent volume 3-.1=2.9m³, but
        # PostGIS's surface serialization cannot preserve Solid interior shells.
        # The old path continued after failed validation. Never publish it as 3.0.
        with pytest.raises(Exception,match="inner shell"):
            async with db.begin_nested():
                await db.execute(text(f"SELECT pg_temp.subtract_wall_openings({wall},ARRAY[{opening}])"))
        return
    result=(await db.execute(text(f"""
        WITH source AS (SELECT {wall} AS wall, {opening} AS opening)
        SELECT pg_temp.is_axis_aligned_box(wall) AS target_is_box,
               ST_AsEWKB(pg_temp.subtract_wall_openings(wall,ARRAY[opening])) AS actual,
               ST_AsEWKB(ST_Force3D(ST_3DDifference(ST_MakeSolid(wall),ST_MakeSolid(opening)))) AS reference
        FROM source
    """))).one()
    # SFCGALは実行ごとに三角面の順序が変わるので、EWKB順序を真値にしない。
    actual=await _metrics(db,result.actual)
    reference=await _metrics(db,result.reference)
    if case!='triangulated-target':
        assert actual[:2]==pytest.approx(reference[:2],abs=1e-8)
    # The old TIN-collection subtraction returned an open surface (31.2m²,
    # signed triangle sum 2.9333m³). Comparing it only with itself hid the error.
    # Independent box-minus-through-opening: 33.2-2+4*.2=32; 3-1*.2=2.8.
    assert actual[:2]==pytest.approx((32.0,2.8),abs=1e-8)
    if case in ("rotated","triangulated-target"):
        assert result.target_is_box is False
        if case=="rotated":
            assert actual[:2]==pytest.approx((32.0,2.8),abs=1e-8)


async def test_circle_pipeline_saves_quantities_and_reuses_cache(async_db_session, wall_case):
    db=async_db_session
    project,wall=wall_case
    pid,mid=project.id,wall.id
    await _opening(db,wall,1.2,1.2,x=.5,circle=True)
    await db.execute(text("SET statement_timeout='45s'"))
    first=await Spatial.run_optimized_pipeline(db,pid,force_recalc=True)
    state=(await db.execute(text("SELECT formwork_area_sfcgal, geometry_hash FROM members WHERE id=:mid"),{"mid":mid})).one()
    assert state.formwork_area_sfcgal==pytest.approx(28.94)
    assert state.geometry_hash
    assert (await Spatial.check_cache_hit(db,pid))["skip_calculation"]
    verification=await Spatial.verify_calculation(db,pid)
    assert verification.is_valid
    assert verification.total_net_volume==pytest.approx(3-128*.6**2*sin(2*pi/128)/2*.2,abs=1e-8)
    second=await Spatial.run_optimized_pipeline(db,pid)
    assert second["status"]=="cache_hit"
    assert first.get("status")!="cache_hit"


@pytest.mark.parametrize("proof_change",["wrong-ewkb-same-hash","missing-table","new-run"])
async def test_volume_proof_is_only_used_for_the_exact_generated_geometry(async_db_session,wall_case,proof_change):
    db=async_db_session
    project,wall=wall_case
    pid=project.id
    await _opening(db,wall,1,2)
    await _calculate(db,project)
    assert (await db.execute(text("SELECT count(*) FROM pg_temp.wall_prism_results"))).scalar_one()==1
    initial=await Spatial.verify_calculation(db,pid)
    assert initial.total_net_volume==pytest.approx(2.6)
    if proof_change=="wrong-ewkb-same-hash":
        # hashが一致しても別geometryの証明は使わない。誤体積で使い回しを検出する。
        await db.execute(text("UPDATE pg_temp.wall_prism_results SET geometry_wkb=ST_AsEWKB(ST_MakePoint(0,0,0)),volume=999"))
    elif proof_change=="missing-table":
        # connectionが替わった状態と同じ: temp tableなしでも既存評価に戻る。
        await db.execute(text("DROP TABLE pg_temp.wall_prism_results"))
    else:
        # 別案件の開口フェーズ開始で、前案件の証明が無言に残らない。
        from uuid import uuid4
        await Spatial.calculate_net_geometries_batch(db,uuid4())
        assert (await db.execute(text("SELECT count(*) FROM pg_temp.wall_prism_results"))).scalar_one()==0
    verified=await Spatial.verify_calculation(db,pid)
    assert verified.total_net_volume==pytest.approx(2.6)


async def test_empty_prism_proof_keeps_zero_volume(async_db_session,wall_case):
    db=async_db_session
    project,wall=wall_case
    await _opening(db,wall,5,3,x=0,z=0)
    await _calculate(db,project)
    values=(await db.execute(text("SELECT volume FROM pg_temp.wall_prism_results"))).scalars().all()
    assert values==[0]
    assert (await Spatial.verify_calculation(db,project.id)).total_net_volume==0


async def test_micro_faces_use_prism_with_partition_independent_net_quantity(async_db_session,wall_case):
    db=async_db_session
    project,wall=wall_case
    await _opening(db,wall,.06,.06,x=2.8,z=.9,circle=True)
    standard,_=await _calculate(db,project)
    net,breakdown=await Spatial.compute_formwork_breakdown(db,project.id,CalculationMode.NET)
    assert (await db.execute(text("SELECT count(*) FROM pg_temp.wall_prism_results"))).scalar_one()==1
    assert standard[wall.id]==31.2
    # 方向条件を満たす128角形の92見込面を含む独立式は31.2214409202㎡。
    assert net[wall.id]==31.22
