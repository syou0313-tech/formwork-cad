"""1 部材の立体差分の失敗で、案件全体の計算を止めない（2026-11-11・計画の追記 2 の確認 2-1）。

実際の SFCGAL で確かめる。失敗する形は「壁の中に、壁を貫かない小さい部材が丸ごと入る」（差分が内側に閉じた
空洞になる）。実務の伏図 6 枚（1,796 部材）では、この形の壁 1 枚で数量が 1 つも出なかった。

確かめること:
  - 失敗した部材だけが「立体計算できなかった部材」になる（根拠 formwork_b_error・減算後の立体なし・再利用の印なし）
  - ほかの部材は計算され、その数量は、失敗した組が無い案件（対照）と同じになる
  - 失敗した部材の数量は 0 や確定済みにならない（幾何の数量を書かない。積算式の側でも集計から外れる）
  - 人が数量を固定した部材の失敗では、根拠も印も書かない（計算は続く）
  - 全部材を 1 文で処理する体積の根拠の段が失敗した時は、部材ごとにやり直して、失敗した部材だけを外す
"""
from uuid import uuid4

import pytest
from sqlalchemy import text

from src.db.models import Floor, Member, Project
from src.db.queries import spatial_queries as sq
from src.services.estimation_service import EstimationService
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial
from src.tasks.calculation_tasks import geometry_failure_message


def _project(test_user, test_organization, name):
    project = Project(id=uuid4(), name=name, created_by=test_user.id, organization_id=test_organization.id)
    floor = Floor(id=uuid4(), project_id=project.id, name='1F', elevation=0)
    return project, floor


def _far_members(floor):
    """失敗する組から離れた所の、ふつうに計算できる壁と柱（柱が壁を貫く）。"""
    return [
        Member(id=uuid4(), floor_id=floor.id, name='W2', type='WAL', width=4, depth=.2, height=3,
               pos_x=20, pos_y=5, pos_z=1.5),
        Member(id=uuid4(), floor_id=floor.id, name='C2', type='COL', width=.6, depth=.6, height=3,
               pos_x=20, pos_y=5, pos_z=1.5),
        Member(id=uuid4(), floor_id=floor.id, name='W3', type='WAL', width=3, depth=.2, height=3,
               pos_x=40, pos_y=5, pos_z=1.5),
    ]


def _failing_pair(floor, **wall_extra):
    """壁（5 × 0.2 × 3）の中に、壁を貫かない小さい柱（0.4 × 0.1 × 1）が丸ごと入る。壁の差分が失敗する。"""
    wall = Member(id=uuid4(), floor_id=floor.id, name='W1', type='WAL', width=5, depth=.2, height=3,
                  pos_x=0, pos_y=0, pos_z=1.5, **wall_extra)
    sealed = Member(id=uuid4(), floor_id=floor.id, name='C1', type='COL', width=.4, depth=.1, height=1,
                    pos_x=0, pos_y=0, pos_z=1.5)
    return wall, sealed


async def _saved(db, member_id):
    return (await db.execute(text(
        'SELECT formwork_area_sfcgal, geometry_hash, net_geometry IS NULL AS no_net, needs_review, review_reason '
        'FROM members WHERE id=:id'), {'id': member_id})).one()


async def _reason_types(db, member_id):
    return (await db.execute(text(
        'SELECT calculation_type FROM calculation_reasons WHERE member_id=:id'), {'id': member_id})).scalars().all()


@pytest.mark.parametrize('pipeline', ['optimized', 'legacy'])
async def test_other_members_get_the_same_quantities_as_without_the_failed_pair(
        async_db_session, test_organization, test_user, pipeline):
    db = async_db_session
    project, floor = _project(test_user, test_organization, 'with failure')
    control, control_floor = _project(test_user, test_organization, 'control')
    wall, sealed = _failing_pair(floor)
    far, control_far = _far_members(floor), _far_members(control_floor)
    db.add_all([project, floor, control, control_floor, wall, sealed, *far, *control_far])
    await db.commit()
    pid, cid, wall_id = project.id, control.id, wall.id
    far_ids = [(m.name, m.id) for m in far]
    control_ids = {m.name: m.id for m in control_far}
    run = Spatial.run_optimized_pipeline if pipeline == 'optimized' else Spatial.run_full_pipeline

    for target in (pid, cid):
        await Spatial.generate_polygons_from_params(db, target)
    result = await run(db, pid)
    control_result = await run(db, cid)

    # 失敗したのは壁 1 枚だけ。計算は最後まで進む
    assert [(item['name'], item['type'], item['floor_name']) for item in result['geometry_failed_members']] \
        == [('W1', 'WAL', '1F')]
    assert control_result['geometry_failed_members'] == []
    wall_row = await _saved(db, wall_id)
    assert wall_row.no_net and wall_row.geometry_hash is None
    assert wall_row.formwork_area_sfcgal is None          # 幾何の数量は書かない（0 にもしない）
    assert wall_row.needs_review and wall_row.review_reason == sq.GEOMETRY_FAILED_REVIEW_REASON
    wall_reasons = await _reason_types(db, wall_id)
    assert wall_reasons.count('formwork_b_error') == 1 and 'formwork_b' not in wall_reasons

    # 離れた所の部材は、失敗した組が無い案件と同じ数量・同じ根拠になる
    for name, member_id in far_ids:
        mine, theirs = await _saved(db, member_id), await _saved(db, control_ids[name])
        assert mine.formwork_area_sfcgal is not None, name
        assert mine.formwork_area_sfcgal == theirs.formwork_area_sfcgal, name
        assert not mine.no_net and mine.geometry_hash is not None, name
        assert 'formwork_b' in await _reason_types(db, member_id), name
        proofs = [(await db.execute(text(
            "SELECT input_values->>'gross_faces_area', input_values->>'contact_deduction' FROM calculation_reasons "
            "WHERE member_id=:id AND calculation_type='formwork_b'"), {'id': mid})).one()
            for mid in (member_id, control_ids[name])]
        assert proofs[0] == proofs[1], name

    # 案件は要再計算のまま。対照は印が下りる（一括の経路だけが印を管理する）
    stale = (await db.execute(text('SELECT calculation_stale_at IS NOT NULL FROM projects WHERE id=:id'),
                              {'id': pid})).scalar_one()
    assert stale
    if pipeline == 'optimized':
        assert result['cache_ineligible_count'] == 1
        assert control_result['cache_ineligible_count'] == 0


async def test_failed_member_is_excluded_by_the_formula_side_and_never_becomes_zero_quantity(
        async_db_session, test_organization, test_user):
    db = async_db_session
    project, floor = _project(test_user, test_organization, 'formula side')
    wall, sealed = _failing_pair(floor)
    far = _far_members(floor)
    db.add_all([project, floor, wall, sealed, *far])
    await db.commit()
    pid, wall_id = project.id, wall.id
    far_ids = [m.id for m in far]
    await Spatial.generate_polygons_from_params(db, pid)
    await Spatial.run_optimized_pipeline(db, pid)

    response = await EstimationService.calculate_project(db, pid)
    by_id = {item['member_id']: item for item in response['results']}
    failed = by_id[str(wall_id)]
    assert failed['calculation_status'] == 'excluded' and failed['has_error']
    assert response['completion']['status'] == 'partial'
    # 集計は、計算できた部材だけの合計（失敗した壁を 0 として足した合計ではなく、壁を外した合計）
    counted = sum(by_id[str(mid)]['adopted_area'] for mid in far_ids) + by_id[str(sealed.id)]['adopted_area']
    assert response['summary']['total_formwork'] == pytest.approx(counted, abs=0.005)
    assert all(by_id[str(mid)]['calculation_status'] == 'calculated' for mid in far_ids)
    # 幾何の失敗の記録は、積算式の計算の後も残る
    assert 'formwork_b_error' in await _reason_types(db, wall_id)


async def test_locked_member_failure_writes_no_record_and_does_not_stop(async_db_session, test_organization, test_user):
    db = async_db_session
    project, floor = _project(test_user, test_organization, 'locked failure')
    wall, sealed = _failing_pair(floor, is_locked=True, formwork_area=12.34, formwork_area_sfcgal=99,
                                 geometry_hash='human-fixed')
    far = _far_members(floor)
    db.add_all([project, floor, wall, sealed, *far])
    await db.commit()
    pid, wall_id = project.id, wall.id
    far_ids = [m.id for m in far]
    await Spatial.generate_polygons_from_params(db, pid)
    result = await Spatial.run_optimized_pipeline(db, pid)

    # 人が数量を固定した部材は「立体計算できなかった部材」に数えない（幾何の数量を使わない部材）
    assert result['geometry_failed_members'] == []
    row = (await db.execute(text(
        'SELECT formwork_area, formwork_area_sfcgal, geometry_hash, needs_review FROM members WHERE id=:id'),
        {'id': wall_id})).one()
    assert (row.formwork_area, row.formwork_area_sfcgal, row.geometry_hash) == (12.34, 99, 'human-fixed')
    assert not row.needs_review
    assert await _reason_types(db, wall_id) == []
    for member_id in far_ids:
        assert (await _saved(db, member_id)).formwork_area_sfcgal is not None


async def test_repeated_failure_keeps_one_error_record(async_db_session, test_organization, test_user):
    db = async_db_session
    project, floor = _project(test_user, test_organization, 'twice')
    wall, sealed = _failing_pair(floor)
    db.add_all([project, floor, wall, sealed])
    await db.commit()
    pid, wall_id = project.id, wall.id
    await Spatial.generate_polygons_from_params(db, pid)
    for _ in range(2):
        result = await Spatial.run_optimized_pipeline(db, pid, force_recalc=True)
        assert len(result['geometry_failed_members']) == 1
    assert (await _reason_types(db, wall_id)).count('formwork_b_error') == 1


async def test_volume_evidence_step_falls_back_to_members_and_marks_only_the_failing_one(
        async_db_session, test_organization, test_user, monkeypatch):
    db = async_db_session
    project, floor = _project(test_user, test_organization, 'volume evidence')
    members = [Member(id=uuid4(), floor_id=floor.id, name=name, type='WAL', width=3, depth=.2, height=3,
                      pos_x=x, pos_y=0, pos_z=1.5) for name, x in (('good1', 0), ('bad', 10), ('good2', 20))]
    db.add_all([project, floor, *members])
    await db.commit()
    pid = project.id
    ids = {m.name: m.id for m in members}
    await Spatial.generate_polygons_from_params(db, pid)
    await Spatial.generate_solids(db, pid)
    await db.execute(sq.BATCH_INIT_NET_GEOMETRY, {'project_id': str(pid)})
    await db.commit()

    # 名前が bad の部材でだけ失敗する文に差し替える（全部材の 1 文は失敗し、部材ごとでは bad だけが失敗する）
    def failing_statement():
        return text("""
            INSERT INTO calculation_reasons (id,project_id,member_id,calculation_type,
                rule_applied,input_values,output_value,reasoning)
            SELECT gen_random_uuid(),f.project_id,m.id,'geometry_volume_before_openings','test','{}'::jsonb,
                1.0 / (CASE WHEN m.name='bad' THEN 0 ELSE 1 END),'test'
            FROM members m JOIN floors f ON f.id=m.floor_id
            WHERE f.project_id=:pid AND m.net_geometry IS NOT NULL
              AND (CAST(:only AS uuid) IS NULL OR m.id=CAST(:only AS uuid))
        """)

    async def no_options(db, project_id):
        return {}

    monkeypatch.setattr(Spatial, '_volume_before_openings_sql', staticmethod(failing_statement))
    monkeypatch.setattr(Spatial, 'geometry_options', staticmethod(no_options))
    await Spatial._save_volume_before_openings(db, pid)

    for name in ('good1', 'good2'):
        assert 'geometry_volume_before_openings' in await _reason_types(db, ids[name]), name
        assert not (await _saved(db, ids[name])).no_net, name
    bad = await _saved(db, ids['bad'])
    assert bad.no_net and bad.geometry_hash is None
    bad_reasons = await _reason_types(db, ids['bad'])
    assert bad_reasons == ['formwork_b_error']
    assert [item['name'] for item in await Spatial.geometry_failed_members(db, pid)] == ['bad']


def test_failure_message_names_members_and_counts_the_rest():
    assert geometry_failure_message([]) is None
    assert geometry_failure_message(None) is None
    one = geometry_failure_message([{'name': 'W46', 'floor_name': '3F', 'type': 'WAL'}])
    assert '1 件' in one and '（3F W46）' in one
    assert 'ほかの部材の数量は計算しました' in one
    many = geometry_failure_message([{'name': f'W{i}', 'floor_name': '2F'} for i in range(7)])
    assert '7 件' in many and '2F W4' in many and '2F W5' not in many and 'ほか 2 件' in many
