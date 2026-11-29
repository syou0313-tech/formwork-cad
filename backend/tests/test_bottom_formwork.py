"""底受けの独立内訳・保存値採用・読み取り専用APIの受入。"""
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import text

from src.db.models import Floor, Member, Opening, Project
from src.db.queries import spatial_queries as sq
from src.services.bottom_formwork import BottomFormwork, bottom_formwork
from src.services.calculation_constants import CalculationMode
from src.services.estimation_service import EstimationService
from src.services.quantity_read_service import QuantityReadService
from src.services.special_formwork_service import SpecialFormworkService
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial


def stub(type_='GIR', **props):
    return SimpleNamespace(id=uuid4(), name='B1', type=type_, pos_x=0, pos_y=0, pos_z=0,
                           properties=props, bottom_face_policy=None)


def test_beam_bottom_excludes_sides_and_column_penetration_is_separate():
    beam = stub()
    result = EstimationService._calc_beam(beam, .3, .5, 4, [])
    # 底 1.2＋側 4.0＋空いた両端 .3×.5×2＝.3
    assert result.net_area == pytest.approx(5.5)
    assert result.bottom_formwork['net_area_m2'] == pytest.approx(1.2)
    column = SimpleNamespace(id=uuid4(), name='C1', type='COL', width=.3, depth=2,
                             height=3, pos_x=0, pos_y=1, pos_z=0)
    result = EstimationService._calc_beam(beam, .3, .5, 4, [column, column])
    # 重複する柱区間でも下面は同じ区間を二度引かない。
    assert result.bottom_formwork['contact_deduction_m2'] == pytest.approx(.6)
    assert result.bottom_formwork['net_area_m2'] == pytest.approx(.6)


@pytest.mark.parametrize('opening_area,expected', [(.49, 20), (.5, 20), (1, 19), (30, 0)])
def test_formula_slab_opening_boundary_and_clamp(opening_area, expected):
    opening = SimpleNamespace(name='O1', width=opening_area, height=1)
    result = EstimationService._calc_slab(stub('SLB'), 4, .2, 5, [opening], .5)
    assert result.bottom_formwork['net_area_m2'] == pytest.approx(expected)
    assert result.net_area == pytest.approx(expected)


def test_excluded_bottom_is_calculated_zero_with_excluded_area():
    member = stub('SLB')
    member.bottom_face_policy = 'exclude'
    result = EstimationService._calc_slab(member, 4, .2, 5, [])
    assert result.bottom_formwork['net_area_m2'] == 0
    assert result.bottom_formwork['excluded_area_m2'] == 20
    assert result.bottom_formwork['status'] == 'excluded'


def test_stairs_use_slope_and_landing_only_and_missing_landing_is_unknown():
    member = stub('STR', landing_width=2, landing_depth=1,
                  step_count=10, riser=300, side_depth=200)
    result = EstimationService._calc_stairs(member, 2, 3, 4)
    assert result.bottom_formwork['net_area_m2'] == pytest.approx(12)
    assert result.net_area > 12
    member.properties = {}
    result = EstimationService._calc_stairs(member, 2, 3, 4)
    assert result.bottom_formwork['gross_area_m2'] == pytest.approx(10)
    assert result.bottom_formwork['net_area_m2'] is None


@pytest.mark.parametrize('method,type_', [('_calc_pit', 'PIT'), ('_calc_eave', 'EVE')])
def test_formula_bottom_types(method, type_):
    result = getattr(EstimationService, method)(stub(type_), 2, .5, 4)
    assert result.bottom_formwork['net_area_m2'] == 8


def test_foundation_beam_bottom_counts_only_when_specified():
    """基準 (1)3)②: 基礎梁は側面。底面は必要な部材だけ指定して拾う"""
    default = EstimationService._calc_foundation_beam(stub('FGB'), 2, .5, 4)
    # 側 .5×4×2＝4、空いた両端 2×.5×2＝2
    assert default.net_area == pytest.approx(6)
    assert default.bottom_formwork['net_area_m2'] == 0
    assert default.bottom_formwork['excluded_area_m2'] == 8
    assert default.bottom_formwork['reason_codes'] == ['FOUNDATION_BEAM_BOTTOM_NOT_COUNTED']
    member = stub('FGB')
    member.bottom_face_policy = 'include'
    specified = EstimationService._calc_foundation_beam(member, 2, .5, 4)
    assert specified.net_area == pytest.approx(14)
    assert specified.bottom_formwork['net_area_m2'] == 8


@pytest.mark.parametrize('method,type_', [('_calc_miz', 'MIZ'), ('_calc_kmb', 'KMB')])
def test_special_bottom_types(method, type_):
    result = getattr(SpecialFormworkService, method)(stub(type_), .4, .5, 2)
    assert result.bottom_formwork['net_area_m2'] == pytest.approx(.8)


def test_invalid_saved_bottom_is_rejected():
    payload = bottom_formwork('geometry_b', 10)
    with pytest.raises(ValidationError):
        BottomFormwork.model_validate({**payload, 'net_area_m2': 9})
    with pytest.raises(ValidationError):
        BottomFormwork.model_validate({**payload, 'net_area_m2': float('nan')})


@pytest.mark.parametrize('contact,opening,expected,total', [
    (.99, 0, 10, 15), (1, 0, 10, 15), (1.01, 0, 8.99, 13.99), (12, 0, 0, 5),
    (0, 12, 0, 3), (-1, 0, None, 15),
])
async def test_geometry_bottom_contact_threshold_and_opening_clamp(contact, opening, expected, total):
    mid = uuid4()
    face = SimpleNamespace(member_id=mid, member_type='SLB', face_idx=1, face_kind='bottom',
                           face_area=10, other_id=uuid4(), other_type='COL', other_order_kind='COL',
                           contact_area=contact)
    side = SimpleNamespace(member_id=mid, member_type='SLB', face_idx=2, face_kind='side',
                           face_area=5, other_id=None)
    db = MagicMock()
    db.commit = AsyncMock()

    async def execute(query, params=None):
        result = MagicMock()
        result.all.return_value = []
        result.fetchall.return_value = []
        result.fetchone.return_value = SimpleNamespace(settings={})
        if query is sq.LIST_FLOORS_ORDERED:
            result.all.return_value = [(uuid4(), '1F')]
        if query is sq.CALC_FACE_CONTACTS_ONE_FLOOR:
            result.all.return_value = [face, side]
        if query is sq.SELECT_SLAB_OPENINGS:
            result.all.return_value = [(str(mid), opening)]
        return result

    db.execute = AsyncMock(side_effect=execute)
    areas, bd = await Spatial.compute_formwork_breakdown(db, uuid4())
    assert areas[mid] == pytest.approx(total)
    assert bd[str(mid)]['bottom_formwork']['net_area_m2'] == (None if expected is None else pytest.approx(expected))
    if opening > 10:
        assert 'OPENING_EXCEEDS_BOTTOM' in bd[str(mid)]['bottom_formwork']['reason_codes']


@pytest.fixture
async def bottom_project(async_db_session, test_organization, test_user):
    project = Project(id=uuid4(), name='底受け受入', organization_id=test_organization.id,
                      created_by=test_user.id)
    async_db_session.add(project)
    await async_db_session.flush()
    floor = Floor(id=uuid4(), project_id=project.id, name='1F', elevation=0)
    async_db_session.add(floor)
    await async_db_session.flush()
    beam = Member(id=uuid4(), floor_id=floor.id, name='B1', type='GIR', width=.3, height=.5, depth=4,
                  geometry='POLYGON((-0.15 -2,0.15 -2,0.15 2,-0.15 2,-0.15 -2))')
    slab = Member(id=uuid4(), floor_id=floor.id, name='S1', type='SLB', width=4, height=.2, depth=5,
                  geometry='POLYGON((8 -2.5,12 -2.5,12 2.5,8 2.5,8 -2.5))')
    async_db_session.add_all([beam, slab])
    await async_db_session.flush()
    async_db_session.add(Opening(id=uuid4(), member_id=slab.id, type='SLB', name='O1', width=1, height=1))
    await async_db_session.commit()
    return project.id, beam.id, slab.id


async def calculate(db, pid):
    await Spatial.generate_solids(db, pid)
    await db.execute(text('''UPDATE members m SET net_geometry = solid_geometry FROM floors f
                            WHERE m.floor_id=f.id AND f.project_id=:pid'''), {'pid': pid})
    await db.commit()
    await Spatial.calculate_formwork_areas(db, pid)
    await EstimationService.calculate_project(db, pid)


async def state(db, pid):
    members = (await db.execute(text('''SELECT m.id, m.xmin::text, formwork_area, formwork_area_sfcgal
        FROM members m JOIN floors f ON m.floor_id=f.id WHERE f.project_id=:pid ORDER BY m.id'''), {'pid': pid})).all()
    reasons = (await db.execute(text('''SELECT id, input_values FROM calculation_reasons
        WHERE project_id=:pid ORDER BY id'''), {'pid': pid})).all()
    return [tuple(row) for row in members], [tuple(row) for row in reasons]


async def test_persisted_b_adoption_and_get_never_writes(async_db_session, bottom_project, client, auth_cookies):
    pid, beam, slab = bottom_project
    await calculate(async_db_session, pid)
    before = await state(async_db_session, pid)
    result = await client.get(f'/api/projects/{pid}/quantities/bottom-formwork', cookies=auth_cookies)
    assert result.status_code == 200, result.text
    data = result.json()
    values = {row['member_id']: row['bottom_formwork'] for row in data['rows']}
    assert values[str(beam)]['source'] == 'geometry_b'
    assert values[str(beam)]['net_area_m2'] == pytest.approx(1.2)
    assert values[str(slab)]['net_area_m2'] == pytest.approx(19)
    assert data['summary']['known_area_m2'] == pytest.approx(20.2)
    assert await state(async_db_session, pid) == before


async def test_missing_stale_and_manual_lock_are_not_zero(async_db_session, bottom_project):
    pid, beam, _ = bottom_project
    result = await QuantityReadService.read_bottom_formwork(async_db_session, pid)
    assert result['summary']['unavailable_count'] == 2
    assert result['summary']['total_area_m2'] is None
    await calculate(async_db_session, pid)
    await async_db_session.execute(text('UPDATE members SET is_locked=true WHERE id=:id'), {'id': beam})
    await async_db_session.commit()
    result = await QuantityReadService.read_bottom_formwork(async_db_session, pid, stale=True)
    assert result['summary']['total_area_m2'] is None
    assert result['summary']['unavailable_count'] == 1
    assert result['summary']['known_area_m2'] == pytest.approx(19)


async def test_approval_preserves_physical_bottom_and_reason_ids(async_db_session, bottom_project):
    pid, _, _ = bottom_project
    await calculate(async_db_session, pid)
    await async_db_session.execute(text('''UPDATE members m SET is_locked_by_approval=true,
        formwork_area=formwork_area*1.1, formwork_area_sfcgal=formwork_area_sfcgal*1.1
        FROM floors f WHERE m.floor_id=f.id AND f.project_id=:pid'''), {'pid': pid})
    await async_db_session.commit()
    before = await state(async_db_session, pid)
    await Spatial.calculate_formwork_areas(async_db_session, pid)
    await EstimationService.calculate_project(async_db_session, pid)
    assert await state(async_db_session, pid) == before
    result = await QuantityReadService.read_bottom_formwork(async_db_session, pid)
    assert result['summary']['known_area_m2'] == pytest.approx(20.2)


async def test_reason_loss_does_not_fallback_to_a(async_db_session, bottom_project):
    pid, _, _ = bottom_project
    await calculate(async_db_session, pid)
    await async_db_session.execute(text("DELETE FROM calculation_reasons WHERE project_id=:pid AND calculation_type='formwork_b'"), {'pid': pid})
    await async_db_session.commit()
    result = await QuantityReadService.read_bottom_formwork(async_db_session, pid)
    assert result['summary']['unavailable_count'] == 2
    assert result['summary']['total_area_m2'] is None


async def test_a_fallback_uses_saved_formula_bottom(async_db_session, bottom_project):
    pid, beam, _ = bottom_project
    await calculate(async_db_session, pid)
    await async_db_session.execute(text('UPDATE members SET formwork_area_sfcgal=NULL WHERE id=:id'), {'id': beam})
    await async_db_session.commit()
    result = await QuantityReadService.read_bottom_formwork(async_db_session, pid)
    item = next(row for row in result['rows'] if row['member_id'] == str(beam))
    assert item['bottom_formwork']['source'] == 'formula_a'
    assert item['bottom_formwork']['net_area_m2'] == pytest.approx(1.2)


async def test_empty_geometry_is_persisted_zero(async_db_session, bottom_project):
    pid, beam, _ = bottom_project
    await calculate(async_db_session, pid)
    await async_db_session.execute(text("UPDATE members SET net_geometry=ST_GeomFromText('GEOMETRYCOLLECTION Z EMPTY') WHERE id=:id"), {'id': beam})
    await async_db_session.commit()
    await Spatial.calculate_formwork_areas(async_db_session, pid)
    result = await QuantityReadService.read_bottom_formwork(async_db_session, pid)
    item = next(row for row in result['rows'] if row['member_id'] == str(beam))
    assert item['bottom_formwork']['net_area_m2'] == 0
    assert item['bottom_formwork']['reason_codes'] == ['FULLY_CONSUMED']


async def test_old_bottom_data_is_upgraded_despite_geometry_cache(async_db_session, bottom_project):
    pid, beam, slab = bottom_project
    for mid in (beam, slab):
        await async_db_session.execute(sq.UPDATE_MEMBER_GEOMETRY_FROM_PARAMS, {'mid': str(mid)})
    await async_db_session.commit()
    await Spatial.generate_solids(async_db_session, pid)
    await Spatial.run_optimized_pipeline(async_db_session, pid, force_recalc=True)
    await async_db_session.execute(text("UPDATE calculation_reasons SET input_values=input_values-'bottom_formwork' WHERE project_id=:pid AND calculation_type='formwork_b'"), {'pid': pid})
    await async_db_session.commit()
    assert (await Spatial.check_cache_hit(async_db_session, pid))['skip_calculation']
    result = await Spatial.run_optimized_pipeline(async_db_session, pid)
    assert not result.get('skipped')
    stored = await QuantityReadService.read_bottom_formwork(async_db_session, pid)
    assert stored['summary']['unavailable_count'] == 0


@pytest.mark.parametrize('latest_missing', [True, False])
@pytest.mark.parametrize('same_timestamp', [True, False])
async def test_bottom_cache_uses_only_latest_reason(
    async_db_session, bottom_project, latest_missing, same_timestamp,
):
    pid, beam, slab = bottom_project
    for mid in (beam, slab):
        await async_db_session.execute(sq.UPDATE_MEMBER_GEOMETRY_FROM_PARAMS, {'mid': str(mid)})
    await async_db_session.commit()
    await Spatial.run_optimized_pipeline(async_db_session, pid, force_recalc=True)
    # Same-time reasons use the same UUID tie-break as the read path.
    reason_id = 'ffffffff-ffff-ffff-ffff-ffffffffffff' if latest_missing else '00000000-0000-0000-0000-000000000000'
    seconds = 0 if same_timestamp else 1 if latest_missing else -1
    await async_db_session.execute(text('''
        INSERT INTO calculation_reasons
            (id, project_id, member_id, calculation_type, rule_applied,
             input_values, output_value, reasoning, created_at)
        SELECT CAST(:reason_id AS uuid), project_id, member_id, calculation_type, rule_applied,
               input_values - 'bottom_formwork', output_value, reasoning,
               created_at + :seconds * interval '1 second'
        FROM calculation_reasons
        WHERE project_id=:pid AND member_id=:mid AND calculation_type='formwork_b'
    '''), {'pid': pid, 'mid': beam, 'reason_id': reason_id, 'seconds': seconds})
    await async_db_session.commit()
    before = await QuantityReadService.read_bottom_formwork(async_db_session, pid)
    assert before['summary']['unavailable_count'] == int(latest_missing)
    assert (await Spatial.check_cache_hit(async_db_session, pid))['skip_calculation']

    result = await Spatial.run_optimized_pipeline(async_db_session, pid)

    assert bool(result.get('skipped')) == (not latest_missing)
    after = await QuantityReadService.read_bottom_formwork(async_db_session, pid)
    assert after['summary']['unavailable_count'] == 0


async def test_org_scope_and_empty_project(client, auth_cookies, other_auth_cookies, bottom_project):
    pid, _, _ = bottom_project
    url = f'/api/projects/{pid}/quantities/bottom-formwork'
    assert (await client.get(url)).status_code == 401
    assert (await client.get(url, cookies=other_auth_cookies)).status_code == 404
    assert (await client.get(url, cookies=auth_cookies)).status_code == 200


@pytest.fixture(autouse=True)
def _no_work_zone(monkeypatch):
    """偽の DB は現場の決めごとの表を読めないので、工区を分けない案件として流す（板 T-K0・工区の試験は test_work_zones）"""
    monkeypatch.setattr("src.services.work_zones.load_selection", AsyncMock(return_value=(None, None)))
