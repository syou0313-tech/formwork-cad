"""Independent volume and boundary oracles for exact orthogonal differences."""
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import text

from src.db.queries import spatial_queries as sq
from src.db.models import Project, Floor, Member
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial
from test_boolean_solid_components import box


@pytest.fixture
async def box_db(async_db_session):
    for helper in (sq.CREATE_PLANAR_FACE_METRICS_FUNC, sq.CREATE_WALL_PLANAR_FACES_FUNC,
                   sq.CREATE_IS_AXIS_BOX_FUNC, sq.CREATE_SOLID_COMPONENTS_FUNC, sq.CREATE_AXIS_BOX_DIFF_FUNC):
        await async_db_session.execute(helper)
    return async_db_session


@pytest.mark.parametrize('target,cuts,volume,area,parts', [
    ((0,0,0,3,3,1), [(1,1,-1,2,2,2)], 8, 32, 1),
    ((0,0,0,3,2,1), [(1,1,-1,2,3,2)], 5, 22, 1),
    ((0,0,0,3,3,3), [(.9,-1,-1,1.1,4,4),(-1,.9,-1,4,1.1,4)], 23.52, 82.88, 4),
    ((-2.5,-.1,0,2.5,.1,3), [(-.5,-1,-1,.5,1,4)], 2.4, 28, 2),
    ((0,0,0,1,1,1), [(1,0,0,2,1,1)], 1, 6, 1),
    ((0,0,0,1,1,1), [(-1,-1,-1,2,2,2)], 0, 0, 0),
])
async def test_outer_boundary_and_decimal_volume_match_independent_formulas(box_db,target,cuts,volume,area,parts):
    operands=','.join(box(*c) for c in cuts)
    row=(await box_db.execute(text(f"""WITH r AS (SELECT * FROM pg_temp.axis_box_difference(
        {box(*target)},ARRAY[{operands}])) SELECT gross_volume_exact,remaining_volume_exact,
        ST_Volume(result_geometry) volume,
        (SELECT COALESCE(SUM(ST_3DArea(d.geom)),0) FROM ST_Dump(result_geometry) d) area,
        CASE WHEN ST_IsEmpty(result_geometry) THEN 0 WHEN GeometryType(result_geometry)='GEOMETRYCOLLECTION'
          THEN ST_NumGeometries(result_geometry) ELSE 1 END parts FROM r"""))).one()
    assert row.remaining_volume_exact==Decimal(str(volume))
    assert row.volume==pytest.approx(volume,abs=1e-12)
    assert row.area==pytest.approx(area,abs=1e-12)
    assert row.parts==parts


async def test_cut_order_duplicates_and_nested_cut_preserve_geometry(box_db):
    target=box(0,0,0,3,3,3)
    a=box(.9,-1,-1,1.1,4,4)
    b=box(-1,.9,-1,4,1.1,4)
    nested=box(.9,0,0,1.1,1,1)
    rows=[]
    for cuts in [[a,b],[b,a],[a,b,a],[a,nested,b]]:
        rows.append((await box_db.execute(text(f"""SELECT ST_AsEWKB(result_geometry) wkb,
            remaining_volume_exact FROM pg_temp.axis_box_difference({target},ARRAY[{','.join(cuts)}])"""))).one())
    assert all(row.remaining_volume_exact==Decimal('23.52') for row in rows)
    # Extra internal cut planes can add harmless collinear vertices. Measurement
    # and volume are invariant; ordering/duplicates (same planes) have exact EWKB.
    assert rows[0].wkb==rows[1].wkb==rows[2].wkb
    for row in rows:
        assert (await box_db.execute(text('SELECT COALESCE(SUM(ST_3DArea(d.geom)),0) FROM ST_Dump(ST_GeomFromEWKB(:g)) d'),
                                    {'g':row.wkb})).scalar_one()==pytest.approx(82.88)


@pytest.mark.parametrize('width',['0.000000000001','0.000000000000001'])
async def test_genuine_thin_remaining_cell_is_not_removed(box_db,width):
    row=(await box_db.execute(text(f"""SELECT remaining_volume_exact,ST_Volume(result_geometry) volume,
        ST_IsEmpty(result_geometry) empty FROM pg_temp.axis_box_difference({box(0,0,0,1,1,1)},
        ARRAY[{box(width,0,0,1,1,1)}])"""))).one()
    assert row.remaining_volume_exact==Decimal(width)
    assert row.volume==pytest.approx(float(width),rel=1e-12,abs=0)
    assert not row.empty


async def test_half_up_boundary_uses_numeric_proof(box_db):
    row=(await box_db.execute(text(f"""SELECT remaining_volume_exact FROM pg_temp.axis_box_difference(
        {box(18.19,0,0,19.7,1,.35)},ARRAY[{box(18.19,0,0,19.19,1,.35)}])"""))).one()
    assert row.remaining_volume_exact==Decimal('.1785')
    assert row.remaining_volume_exact.quantize(Decimal('.001'),rounding='ROUND_HALF_UP')==Decimal('.179')


async def test_exact_memo_is_optional_and_rejects_hash_collision(box_db):
    query=text(f"""SELECT ST_AsEWKB(result_geometry) wkb,remaining_volume_exact
        FROM pg_temp.axis_box_difference({box(0,0,0,3,3,1)},ARRAY[{box(1,1,-1,2,2,2)}])""")
    original=(await box_db.execute(query)).one()
    assert original.remaining_volume_exact==Decimal('8')
    # A matching digest alone cannot authorize another shape's quantity.
    await box_db.execute(text("UPDATE pg_temp.axis_box_results SET target_wkb='\\x00'::bytea, remaining_raw=99"))
    collision=(await box_db.execute(query)).one()
    assert collision==original
    # Missing connection-local state affects performance only, never quantity.
    await box_db.execute(text('DROP TABLE pg_temp.axis_box_results'))
    recomputed=(await box_db.execute(query)).one()
    assert recomputed==original


async def test_memo_keeps_raw_and_generation_grid_quantities_separate(box_db):
    query=f"""SELECT ST_AsEWKB(result_geometry) wkb,remaining_volume_exact
        FROM pg_temp.axis_box_difference({box(0,0,0,1,1,1)},
            ARRAY[{box('0.000000000001',0,0,1,1,1)}], :grid)"""
    raw=(await box_db.execute(text(query),{'grid':None})).one()
    grid=(await box_db.execute(text(query),{'grid':Decimal('.0005')})).one()
    again=(await box_db.execute(text(query),{'grid':None})).one()
    assert raw.remaining_volume_exact==Decimal('0.000000000001')
    assert grid.remaining_volume_exact==0
    assert raw.wkb==grid.wkb==again.wkb
    assert again.remaining_volume_exact==raw.remaining_volume_exact


@pytest.mark.parametrize('elevation,pos_z',[(0,-2.575),(10000,-2.575),(-10000,-2.575)])
async def test_generated_grid_proof_is_exact_after_negative_or_translated_z(
        async_db_session,test_organization,test_user,elevation,pos_z):
    db=async_db_session
    project=Project(id=uuid4(),name='grid volume oracle',organization_id=test_organization.id,created_by=test_user.id)
    floor=Floor(id=uuid4(),project_id=project.id,name='test',elevation=elevation)
    wall=Member(id=uuid4(),floor_id=floor.id,name='wall',type='WAL',width=1.51,depth=1,height=.35,
                pos_x=18.945,pos_y=.5,pos_z=pos_z)
    col=Member(id=uuid4(),floor_id=floor.id,name='cut',type='COL',width=1,depth=1,height=.35,
               pos_x=18.69,pos_y=.5,pos_z=pos_z)
    db.add_all([project,floor,wall,col]);await db.commit()
    pid,wid=project.id,wall.id
    await Spatial.generate_polygons_from_params(db,pid)
    await Spatial.generate_solids(db,pid)
    await Spatial.calculate_net_geometries_batch(db,pid)
    proof=(await db.execute(text("SELECT input_values FROM calculation_reasons WHERE member_id=:mid AND calculation_type='geometry_volume_before_openings'"),{'mid':wid})).scalar_one()
    assert Decimal(proof['gross_solid_volume_exact_m3'])==Decimal('1.51')*Decimal('.35')
    assert Decimal(proof['remaining_volume_before_openings_exact_m3'])==Decimal('.1785')
    assert Decimal(proof['exact_coordinate_grid_m'])==Decimal('.0005')
    # Change the saved net while retaining the original inputs: a fresh durable
    # proof must reject this mismatch instead of carrying the old decimal value.
    await db.execute(text('UPDATE members SET net_geometry=ST_Translate(net_geometry,.01,0,0) WHERE id=:mid'),{'mid':wid})
    await Spatial._save_volume_before_openings(db,pid)
    changed=(await db.execute(text("SELECT input_values FROM calculation_reasons WHERE member_id=:mid AND calculation_type='geometry_volume_before_openings'"),{'mid':wid})).scalar_one()
    assert 'remaining_volume_before_openings_exact_m3' not in changed


def test_axis_box_cache_ddl_matches_the_function():
    """体積の照合が用意する表（AXIS_BOX_CACHE_DDL）は、関数の中の CREATE と同じ定義（違うと、照合が先に表を作った
    接続で関数の INSERT が壊れる・2026-11-14）"""
    import re

    def norm(value):
        return re.sub(r"\s+", " ", value).strip().rstrip(";").strip()

    body = str(sq.CREATE_AXIS_BOX_DIFF_FUNC.text)
    start = body.index("CREATE TEMP TABLE IF NOT EXISTS axis_box_results")
    end = body.index(");", start) + 1
    assert norm(body[start:end]) == norm(sq.AXIS_BOX_CACHE_DDL)


async def test_verification_uses_the_exact_box_volume_and_keeps_the_total(box_db, test_organization, test_user, caplog):
    """体積の照合は、正味の立体が箱の差の結果と同じ形なら、覚えた 10 進の体積で測る（重い ST_Volume を飛ばす）。
    合計は ST_Volume で測った値と同じで、照合の結果は変わらない（柱が基礎梁を貫くと基礎梁の面が増え、岐阜で照合が
    約 5 分から 18.5 分に延びた・2026-11-14）"""
    import logging

    db = box_db
    project = Project(id=uuid4(), name='verify box cache', organization_id=test_organization.id, created_by=test_user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name='1F', elevation=0)
    beam = Member(id=uuid4(), floor_id=floor.id, name='FG1', type='FGB', width=3, depth=1, height=1,
                  pos_x=1.5, pos_y=.5, pos_z=.5)
    db.add_all([project, floor, beam])
    await db.flush()
    await db.execute(text(f"""UPDATE members SET solid_geometry=ST_MakeSolid({box(0,0,0,3,1,1)}),
        net_geometry=(SELECT result_geometry FROM pg_temp.axis_box_difference({box(0,0,0,3,1,1)},ARRAY[{box(1,-1,-1,2,2,2)}]))
        WHERE id=:id"""), {'id': beam.id})
    caplog.set_level(logging.INFO, logger='src.services.spatial_calculation_service_v2')
    result = await Spatial.verify_calculation(db, project.id)
    direct = (await db.execute(text("SELECT ST_Volume(net_geometry) FROM members WHERE id=:id"),
                               {'id': beam.id})).scalar_one()
    assert result.is_valid and direct == pytest.approx(2.0, abs=1e-12)
    assert result.total_net_volume == pytest.approx(direct, abs=1e-12)
    assert '箱の差の結果で測った 1 個' in caplog.text


async def test_measuring_both_catches_a_memo_that_disagrees_with_st_volume(box_db, test_organization, test_user,
                                                                          monkeypatch):
    """両方で測る照合（CALC_VERIFY_VOLUME_BOTH=1・答えの棚の全部の再計算）は、覚えた箱の差の体積が正味の立体の ST_Volume と
    0.001m³ を超えて違えば不合格にする。速い道（印なし）は覚えた体積を使うので、同じ食い違いを黙って通す
    （独立の測り直しが要る理由・2026-11-14 壁打ち）"""
    db = box_db
    project = Project(id=uuid4(), name='verify both', organization_id=test_organization.id, created_by=test_user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name='1F', elevation=0)
    beam = Member(id=uuid4(), floor_id=floor.id, name='FG1', type='FGB', width=3, depth=1, height=1,
                  pos_x=1.5, pos_y=.5, pos_z=.5)
    db.add_all([project, floor, beam])
    await db.flush()
    await db.execute(text(f"""UPDATE members SET solid_geometry=ST_MakeSolid({box(0,0,0,3,1,1)}),
        net_geometry=(SELECT result_geometry FROM pg_temp.axis_box_difference({box(0,0,0,3,1,1)},ARRAY[{box(1,-1,-1,2,2,2)}]))
        WHERE id=:id"""), {'id': beam.id})
    monkeypatch.setenv("CALC_VERIFY_VOLUME_BOTH", "1")
    agreeing = await Spatial.verify_calculation(db, project.id)
    assert agreeing.is_valid and agreeing.messages == []
    await db.execute(text("UPDATE pg_temp.axis_box_results SET remaining_raw = remaining_raw + 0.01"))
    disagreeing = await Spatial.verify_calculation(db, project.id)
    assert not disagreeing.is_valid
    assert "0.001m³ を超えた部材が 1 個" in disagreeing.messages[0]
    monkeypatch.delenv("CALC_VERIFY_VOLUME_BOTH")
    fast = await Spatial.verify_calculation(db, project.id)
    assert fast.is_valid and fast.total_net_volume == pytest.approx(2.01, abs=1e-9)   # 速い道は覚えた体積をそのまま使う


async def _volume_calls(db):
    return (await db.execute(text("""
        SELECT COALESCE(SUM(calls), 0) FROM pg_stat_xact_user_functions
        WHERE funcid='cg_volume(geometry)'::regprocedure
    """))).scalar_one()


async def test_axis_box_validation_reuses_only_the_same_validated_boundary(box_db):
    """同じ切り手が複数の部材に接しても、検証済みの立体を再度測らない。"""
    db = box_db
    await db.execute(text("SET LOCAL track_functions = 'all'"))
    before = await _volume_calls(db)
    left, right = box(0, 0, 0, 1, 1, 1), box(2, 0, 0, 3, 1, 1)
    cut = box(1, 0, 0, 2, 1, 1)

    async def difference(target, cutter):
        return (await db.execute(text(f"""
            SELECT remaining_volume_exact, ST_AsEWKB(result_geometry)
            FROM pg_temp.axis_box_difference({target}, ARRAY[{cutter}])
        """))).one()

    # 接するだけの箱なので、切り取る体積はゼロ。元の部材2つと相手1つを測る。
    original = await difference(left, cut)
    assert original[0] == (await difference(right, cut))[0] == 1
    assert await _volume_calls(db) - before == 3
    # 同じ外接箱でも面の向きを反転したら不正な立体。既存の検証を通し、必ず弾く。
    with pytest.raises(Exception, match="Invalid box solid orientation"):
        async with db.begin_nested():
            await difference(left, f"ST_Reverse({cut})")
    # 形状の差分結果も入力の検証結果もなくなった場合は測り直す。
    await db.execute(text("DROP TABLE pg_temp.validated_axis_boxes, pg_temp.axis_box_results"))
    cold = await _volume_calls(db)
    assert await difference(left, cut) == original
    assert await _volume_calls(db) - cold == 2


async def test_double_verification_measures_each_matching_solid_once(
    box_db, test_organization, monkeypatch,
):
    """独立した体積の検算は全ての一致部材で行い、集計項目ごとには繰り返さない。"""
    db = box_db
    project = Project(id=uuid4(), name="verification count", organization_id=test_organization.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    db.add_all([project, floor])
    await db.flush()
    for x in (0, 4):
        beam = Member(id=uuid4(), floor_id=floor.id, name=f"FG{x}", type="FGB",
                      width=3, depth=1, height=1, pos_x=x + 1.5, pos_y=.5, pos_z=.5)
        db.add(beam)
        await db.flush()
        solid = box(x, 0, 0, x + 3, 1, 1)
        cut = box(x + 1, -1, -1, x + 2, 2, 2)
        await db.execute(text(f"""
            UPDATE members SET solid_geometry=ST_MakeSolid({solid}),
                net_geometry=(SELECT result_geometry
                    FROM pg_temp.axis_box_difference({solid}, ARRAY[{cut}]))
            WHERE id=:id
        """), {"id": beam.id})

    # PostGIS 3.5 の ST_Volume が呼ぶ CG_Volume を実測する。接続のこの取引だけで
    # 計数し、立体を組み立てたときの呼出数と通常の検証分を除く。
    await db.execute(text("SET LOCAL track_functions = 'all'"))

    monkeypatch.delenv("CALC_VERIFY_VOLUME_BOTH", raising=False)
    before = await _volume_calls(db)
    normal = await Spatial.verify_calculation(db, project.id)
    after_normal = await _volume_calls(db)
    monkeypatch.setenv("CALC_VERIFY_VOLUME_BOTH", "1")
    independent = await Spatial.verify_calculation(db, project.id)
    assert independent == normal
    assert independent.is_valid and independent.total_net_volume == pytest.approx(4)
    assert await _volume_calls(db) - after_normal == (after_normal - before) + 2
