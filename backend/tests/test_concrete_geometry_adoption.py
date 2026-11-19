"""Independent volumes must reach persisted quantities, the API, and report reads."""
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import text

from src.db.models import CalculationReason, Floor, Member, Opening, Project
from src.services.estimation_service import EstimationService, _apply_concrete_geometry
from src.services.formwork_result import FormworkResult
from src.services.quantity_read_service import QuantityReadService
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial
from src.services.calculation_scope_review import project_calculation_scope
from src.utils.jis_round import jis_round


@pytest.mark.parametrize('shape,height,volume', [
    ('POLYGON((19.19 0.51,19.7 0.51,19.7 4.235,19.19 4.235,19.19 0.51))', 3.5, 6.649125),
    ('POLYGON((19.19 0,19.7 0,19.7 1,19.19 1,19.19 0))', .35, .1785),
    ('POLYGON((0 0,5 0,5 5,0 5,0 0),(2 2,2 3,3 3,3 2,2 2))', .2, 4.8),
])
def test_decimal_prism_stays_stable_at_rounding_boundary(shape, height, volume):
    from src.services.estimation_service import _decimal_prism_volume
    exact = _decimal_prism_volume(shape, height)
    assert float(exact) == volume
    member = SimpleNamespace(type='FGB', width=.51, depth=1, height=height,
        plan_wkt=shape, b_inputs={'gross_solid_volume_m3':volume-1e-14,
                                 'remaining_volume_before_openings_m3':volume-1e-14})
    result = FormworkResult(member_id='1', member_name='boundary', member_type='FGB',
        gross_area=1, deduction=0, net_area=1, concrete_volume=.51*height, reasons=[])
    _apply_concrete_geometry(member, result)
    assert result.concrete_volume == volume
    assert jis_round(result.concrete_volume, 3) == jis_round(volume, 3)


def test_exact_boolean_evidence_preserves_half_up_boundary():
    member = SimpleNamespace(type='WAL', width=1.51, depth=1, height=.35,
        b_inputs={'gross_solid_volume_m3':.5285, 'remaining_volume_before_openings_m3':.1784999999999994,
                  'gross_solid_volume_exact_m3':'0.5285', 'remaining_volume_before_openings_exact_m3':'0.1785'})
    result = FormworkResult(member_id='1', member_name='half', member_type='WAL',
        gross_area=1, deduction=0, net_area=1, concrete_volume=1.51*.35, reasons=[])
    proof = _apply_concrete_geometry(member, result)
    assert proof['source'] == 'decimal_orthogonal_difference'
    assert jis_round(result.concrete_volume, 3) == .179



def test_uncut_exact_geometry_uses_decimal_plan_without_z_translation_noise():
    member = SimpleNamespace(type='FGB', width=.51, depth=1, height=.35,
        plan_wkt='POLYGON((19.19 0,19.7 0,19.7 1,19.19 1,19.19 0))',
        b_inputs={'gross_solid_volume_exact_m3':'0.178499999999999949',
                  'remaining_volume_before_openings_exact_m3':'0.178499999999999949'})
    result = FormworkResult(member_id='1', member_name='uncut translated solid', member_type='FGB',
        gross_area=1, deduction=0, net_area=1, concrete_volume=.51*.35, reasons=[])
    proof = _apply_concrete_geometry(member, result)
    assert proof['source'] == 'decimal_plan_outline_prism'
    assert result.concrete_volume == .1785
    assert jis_round(result.concrete_volume, 3) == .179


def test_exact_small_deduction_is_not_erased_at_rounding_boundary():
    # A true .5 mm cube cut below .1785 must round down, unlike float noise.
    member = SimpleNamespace(type='WAL', width=.3, depth=.7, height=.85,
        plan_wkt='POLYGON((0 0,.3 0,.3 .7,0 .7,0 0))',
        b_inputs={'gross_solid_volume_m3':.1785,
                  'remaining_volume_before_openings_m3':.178499999875,
                  'gross_solid_volume_exact_m3':'0.1785',
                  'remaining_volume_before_openings_exact_m3':'0.178499999875'})
    result = FormworkResult(member_id='1', member_name='tiny genuine cut', member_type='WAL',
        gross_area=1, deduction=0, net_area=1, concrete_volume=.3*.7*.85, reasons=[])
    proof = _apply_concrete_geometry(member, result)
    assert proof['source'] == 'decimal_orthogonal_difference'
    assert result.concrete_volume == .178499999875
    assert jis_round(result.concrete_volume, 3) == .178



@pytest.mark.parametrize('kind,shape,width,depth,height,gross,opening', [
    ('WAL', 'POLYGON((0 0,4 0,4 .4,0 .2,0 0))', 4, .4, 3, 3.6, .4),
    ('SLB', 'POLYGON((0 0,3 0,3 1,1 1,1 3,0 3,0 0))', 3, 3, .2, 1, .2),
])
def test_nonrectangular_opening_volume_requires_independent_partition(
    kind, shape, width, depth, height, gross, opening,
):
    # A's bounding thickness/whole opening area cannot prove the actual local cut.
    # For the trapezoid wall, a 1 m wide opening at x=.5..1.5 cuts .25 m3,
    # while the rectangular A formula removes .4 m3. Never label 3.2 as final.
    member = SimpleNamespace(type=kind, width=width, depth=depth, height=height,
        plan_wkt=shape, opening_count=1,
        b_inputs={'gross_solid_volume_m3':gross, 'remaining_volume_before_openings_m3':gross})
    result = FormworkResult(member_id='1', member_name='nonrectangular opening', member_type=kind,
        gross_area=1, deduction=0, net_area=1,
        concrete_volume=width*depth*height-opening, reasons=[])
    proof = _apply_concrete_geometry(member, result)
    assert result.has_error is True
    assert proof.get('error')


@pytest.mark.parametrize("gross,remaining,opening,expected,error", [
    (3, 2.4, 0, 2.4, False), (3, 3, .2, 2.8, False),
    (3, 3, 0, 3, False), (3, 2.4, .2, None, True),
    (3, 4, 0, None, True), (3, float('nan'), 0, None, True),
])
def test_volume_and_opening_contract(gross, remaining, opening, expected, error):
    member = SimpleNamespace(type='WAL', width=5, depth=.2, height=3,
        b_inputs={'gross_solid_volume_m3':gross, 'remaining_volume_before_openings_m3':remaining})
    result = FormworkResult(member_id='1', member_name='wall', member_type='WAL',
        gross_area=30, deduction=0, net_area=30, concrete_volume=3-opening, reasons=[])
    proof = _apply_concrete_geometry(member, result)
    assert result.has_error is error
    if not error:
        assert result.concrete_volume == pytest.approx(expected)
        assert proof['standard_opening_deduction_m3'] == pytest.approx(opening)


# 部材重複と開口の併存（2026-11-19）: 形の計算 B が「開口の立体の体積」と「重なりと開口を両方引いた残り」を
# 10 進で測れていて、開口の立体が積算式 A の開口控除の体積と一致する時だけ、その残りを体積にする。
# 壁 5×0.2×3=3。重なり 0.6、開口 A 0.2。交わり 0.1 なら残り 3−0.6−0.2+0.1=2.3
@pytest.mark.parametrize("opening_solid,after_both,expected,error", [
    ('0.2', '2.3', 2.3, False),            # 交わり 0.1 を 1 回だけ引く
    ('0.2', '2.2', 2.2, False),            # 交わり 0（離れている）
    ('0.3', '2.1', None, True),            # 開口の立体が A の控除と合わない（小さい開口を A が引かない等）
    (None, '2.3', None, True),             # 測れていない（円形・箱でない開口）
    ('0.2', None, None, True),
    ('0.2', '2.5', None, True),            # 交わり 0.3 が開口の立体 0.2 より大きい根拠は不正
    ('0.2', '2.1', None, True),            # 交わりが負（−0.1）の根拠は不正
])
def test_member_overlap_with_opening_uses_the_exact_remaining_only_when_it_matches(
        opening_solid, after_both, expected, error):
    proof = {'gross_solid_volume_m3': 3, 'remaining_volume_before_openings_m3': 2.4,
             'gross_solid_volume_exact_m3': '3', 'remaining_volume_before_openings_exact_m3': '2.4'}
    if opening_solid is not None:
        proof['opening_solid_volume_exact_m3'] = opening_solid
    if after_both is not None:
        proof['remaining_volume_after_openings_exact_m3'] = after_both
    member = SimpleNamespace(type='WAL', width=5, depth=.2, height=3, b_inputs=proof)
    result = FormworkResult(member_id='1', member_name='wall', member_type='WAL',
        gross_area=30, deduction=0, net_area=30, concrete_volume=2.8, reasons=[])
    got = _apply_concrete_geometry(member, result)
    assert result.has_error is error, result.reasons
    if error:
        assert any('併存' in r for r in result.reasons), result.reasons
    else:
        assert result.concrete_volume == pytest.approx(expected)
        # 交わり = 両方引いた残り −（重なりだけ引いた残り − 開口の立体）
        assert got['member_overlap_inside_openings_m3'] == pytest.approx(expected - (2.4 - 0.2))
        assert got['source'] == 'decimal_orthogonal_difference_with_openings'


@pytest.mark.parametrize('kind', ['L', 'split', 'split_boundary'])
async def test_actual_geometry_volume_reaches_saved_api_and_report(
    client, auth_cookies, async_db_session, test_organization, test_user, kind,
):
    db = async_db_session
    project = Project(id=uuid4(), name='volume adoption', created_by=test_user.id,
                      organization_id=test_organization.id, quantity_basis='shop')
    floor = Floor(id=uuid4(), project_id=project.id, name='1F', elevation=0)
    if kind == 'L':
        member = Member(id=uuid4(), floor_id=floor.id, type='SLB', name='L slab',
            width=3, depth=3, height=.2, pos_x=1.5, pos_y=1.5, pos_z=.1,
            geometry='POLYGON((0 0,3 0,3 1,1 1,1 3,0 3,0 0))')
        expected = 1.0  # (3*3 - 2*2) * .2
    elif kind == 'split_boundary':
        member = Member(id=uuid4(), floor_id=floor.id, type='WAL', name='half up wall',
            width=1.51, depth=1, height=.35, pos_x=18.945, pos_y=.5, pos_z=.175)
        db.add(Member(id=uuid4(), floor_id=floor.id, type='COL', name='half up cutter',
            width=1, depth=1, height=.35, pos_x=18.69, pos_y=.5, pos_z=.175))
        expected = .179  # .51 * 1 * .35 = .1785, HALF_UP to three decimals.
    else:
        member = Member(id=uuid4(), floor_id=floor.id, type='WAL', name='split wall',
            width=5, depth=.2, height=3, pos_x=0, pos_y=0, pos_z=1.5)
        db.add(Member(id=uuid4(), floor_id=floor.id, type='COL', name='column',
            width=1, depth=1, height=3, pos_x=0, pos_y=0, pos_z=1.5))
        expected = 2.4  # 5*.2*3 - 1*.2*3
    db.add_all([project, floor, member])
    await db.commit()
    pid, mid = project.id, member.id
    if kind != 'L':
        await Spatial.generate_polygons_from_params(db, pid)
    await Spatial.run_optimized_pipeline(db, pid, force_recalc=True)
    result = await EstimationService.calculate_project(db, pid)
    actual = next(r for r in result['results'] if r['member_id'] == str(mid))
    assert actual['concrete_volume'] == pytest.approx(expected)
    assert actual['has_error'] is False
    saved = (await db.execute(text('SELECT concrete_volume FROM members WHERE id=:id'), {'id':mid})).scalar_one()
    assert saved == pytest.approx(expected)
    report = await QuantityReadService.read_project_quantities(db, pid)
    assert next(r for r in report['results'] if r['member_id'] == str(mid))['concrete_volume'] == pytest.approx(expected)
    response = await client.get(f'/api/projects/{pid}/calculation', cookies=auth_cookies)
    assert response.status_code == 200, response.text
    assert next(r for r in response.json()['details'] if r['id'] == str(mid))['concrete_volume'] == pytest.approx(expected)


async def test_failed_geometry_blocks_stale_quantity_and_approval(
    client, auth_cookies, async_db_session, test_organization, test_user,
):
    db = async_db_session
    project = Project(id=uuid4(), name='failed volume', created_by=test_user.id,
                      organization_id=test_organization.id)
    floor = Floor(id=uuid4(), project_id=project.id, name='1F', elevation=0)
    member = Member(id=uuid4(), floor_id=floor.id, type='WAL', name='old wall',
        width=5, depth=.2, height=3, pos_x=0, pos_y=0, pos_z=1.5,
        formwork_area=30, formwork_area_sfcgal=99, concrete_volume=3)
    reason = CalculationReason(id=uuid4(), project_id=project.id, member_id=member.id,
        calculation_type='formwork_b_error', rule_applied='failure test', input_values={},
        output_value=0, reasoning='立体計算エラー: unsupported inner shell')
    db.add_all([project, floor, member])
    await db.flush()
    db.add(reason)
    await db.commit()
    pid, mid = project.id, member.id
    response = await client.get(f'/api/projects/{pid}/calculation', cookies=auth_cookies)
    assert response.status_code == 200, response.text
    row = next(r for r in response.json()['details'] if r['id'] == str(mid))
    assert row['calculation_status'] == 'excluded'
    assert row['concrete_volume'] == 0
    scope = (await client.get(f'/api/projects/{pid}/calculation-scope', cookies=auth_cookies)).json()
    assert any(i['code'] == 'CALCULATION_ERROR' and i['level'] == 'blocker' for i in scope['issues'])
    assert scope['summary']['can_approve'] is False
    # Reads never erase the previous saved evidence.
    assert (await db.execute(text('SELECT formwork_area_sfcgal FROM members WHERE id=:id'), {'id':mid})).scalar_one() == 99


@pytest.mark.parametrize('width,height,expected', [(.6, .6, 3), (1, 1, 2.8)])
async def test_standard_opening_threshold_survives_physical_geometry_volume(
    async_db_session, test_organization, test_user, width, height, expected,
):
    db = async_db_session
    project = Project(id=uuid4(), name='opening concrete', created_by=test_user.id,
                      organization_id=test_organization.id)
    floor = Floor(id=uuid4(), project_id=project.id, name='1F', elevation=0)
    wall = Member(id=uuid4(), floor_id=floor.id, type='WAL', name='wall with opening',
        width=5, depth=.2, height=3, pos_x=0, pos_y=0, pos_z=1.5)
    db.add_all([project, floor, wall])
    await db.flush()
    db.add(Opening(id=uuid4(), member_id=wall.id, type='AW', name='opening', shape='rect',
        width=width, height=height, offset_x=1, offset_z=1, area=width*height))
    await db.commit()
    pid, mid = project.id, wall.id
    await Spatial.generate_polygons_from_params(db, pid)
    await Spatial.run_optimized_pipeline(db, pid, force_recalc=True)
    result = await EstimationService.calculate_project(db, pid)
    assert next(r for r in result['results'] if r['member_id'] == str(mid))['concrete_volume'] == pytest.approx(expected)
    physical = (await db.execute(text('SELECT ST_Volume(net_geometry) FROM members WHERE id=:id'), {'id':mid})).scalar_one()
    assert physical == pytest.approx(3-width*height*.2)


async def test_existing_plan_hole_and_duplicate_opening_are_not_deducted_twice(
    async_db_session, test_organization, test_user,
):
    db = async_db_session
    project = Project(id=uuid4(), name='duplicate void', created_by=test_user.id,
                      organization_id=test_organization.id)
    floor = Floor(id=uuid4(), project_id=project.id, name='1F', elevation=0)
    slab = Member(id=uuid4(), floor_id=floor.id, type='SLB', name='hole slab',
        width=5, depth=5, height=.2, pos_x=2.5, pos_y=2.5, pos_z=.1,
        geometry='POLYGON((0 0,5 0,5 5,0 5,0 0),(2 2,2 3,3 3,3 2,2 2))')
    db.add_all([project, floor, slab])
    await db.flush()
    db.add(Opening(id=uuid4(), member_id=slab.id, type='OTHER', name='same void',
        width=1, height=1, offset_x=2, offset_z=2, area=1))
    await db.commit()
    pid, mid = project.id, slab.id
    await Spatial.run_optimized_pipeline(db, pid, force_recalc=True)
    result = await EstimationService.calculate_project(db, pid)
    row = next(r for r in result['results'] if r['member_id'] == str(mid))
    assert row['has_error'] is True and row['calculation_status'] == 'excluded'
    assert row['concrete_volume'] == 0
    assert any('輪郭の内孔と開口' in r for r in row['reasons'])
    report = await QuantityReadService.read_project_quantities(db, pid)
    assert next(r for r in report['results'] if r['member_id'] == str(mid))['concrete_volume'] == 0


@pytest.mark.parametrize('x,overlap', [(0, True), (2, False)])
async def test_same_priority_overlap_is_explicit_review_not_silent_net_quantity(
    async_db_session, test_organization, test_user, x, overlap,
):
    db = async_db_session
    project = Project(id=uuid4(), name='same priority', created_by=test_user.id,
                      organization_id=test_organization.id)
    floor = Floor(id=uuid4(), project_id=project.id, name='1F', elevation=0)
    # 順序を決めていない組（壁と手摺壁）。基礎と基礎梁は基準の順序で引くので対象ではない
    foundation = Member(id=uuid4(), floor_id=floor.id, type='WAL', name='foundation',
        width=2, depth=2, height=1, pos_x=0, pos_y=0, pos_z=.5)
    beam = Member(id=uuid4(), floor_id=floor.id, type='HRW', name='beam',
        width=2, depth=1, height=1, pos_x=x, pos_y=0, pos_z=.5)
    db.add_all([project, floor, foundation, beam])
    await db.commit()
    pid = project.id
    await Spatial.generate_polygons_from_params(db, pid)
    await Spatial.run_optimized_pipeline(db, pid, force_recalc=True)
    await EstimationService.calculate_project(db, pid)
    scope = await project_calculation_scope(db, project)
    issues = [i for i in scope['issues'] if i['code'] == 'SAME_PRIORITY_OVERLAP']
    assert len(issues) == (2 if overlap else 0)
    if overlap:
        assert all(i['level'] == 'review' for i in issues)
        assert scope['summary']['requires_scope_review'] is True
