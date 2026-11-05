"""独立した基準例: MLIT R5 第4編第2章第2節1(1)4 / 1(2)3。

期待値は直方体と開口の寸法から手計算し、製品の計算 helper を使わない。
このファイルの DB 試験は合成モデル専用の隔離 DB で実行する。
"""
from math import pi
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import text

from src.db.models import Floor, Member, Opening, Project
from src.services.estimation_service import EstimationService
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial


def _opening(area):
    return SimpleNamespace(name="synthetic opening", width=1.0, height=area,
                           area=area, type="OTHER", shape="rect", diameter=None)


@pytest.mark.parametrize("kind", ["WAL", "SLB"])
@pytest.mark.parametrize("area,expected_volume", [(0.49, 3.0), (0.50, 3.0), (0.51, 2.898)])
def test_opening_concrete_volume_below_at_above_half_m2(kind, area, expected_volume):
    """5×3×0.2の部材。0.5㎡以下は体積不変、0.51㎡なら0.102m³控除。"""
    member = SimpleNamespace(id=uuid4(), name="synthetic", type=kind,
                             bottom_face_policy=None)
    if kind == "WAL":
        result = EstimationService._calc_wall(member, 5, 3, .2, [_opening(area)])
    else:
        result = EstimationService._calc_slab(member, 5, .2, 3, [_opening(area)])
    assert not result.has_error
    assert result.concrete_volume == pytest.approx(expected_volume)


@pytest.mark.parametrize("kind", ["WAL", "SLB"])
@pytest.mark.parametrize("threshold,expected_volume", [(.2, 2.902), (.5, 3.0)])
def test_concrete_opening_uses_project_threshold(kind, threshold, expected_volume):
    member = SimpleNamespace(id=uuid4(), name="synthetic", type=kind, bottom_face_policy=None)
    calc, height, depth = ((EstimationService._calc_wall, 3, .2) if kind == "WAL"
                           else (EstimationService._calc_slab, .2, 3))
    result = calc(member, 5, height, depth, [_opening(.49)], threshold)
    assert result.concrete_volume == pytest.approx(expected_volume)


@pytest.mark.parametrize("kind", ["WAL", "SLB"])
def test_concrete_circle_uses_area_ssot_once(kind):
    member = SimpleNamespace(id=uuid4(), name="synthetic", type=kind, bottom_face_policy=None)
    opening = SimpleNamespace(name="circle", width=1.2, height=1.2,
                              area=pi * .6 ** 2, shape="circle", diameter=1.2)
    calc, height, depth = ((EstimationService._calc_wall, 3, .2) if kind == "WAL"
                           else (EstimationService._calc_slab, .2, 3))
    result = calc(member, 5, height, depth, [opening])
    assert result.concrete_volume == pytest.approx(3 - pi * .6 ** 2 * .2)


@pytest.mark.parametrize("kind", ["WAL", "SLB"])
def test_excess_opening_volume_is_bounded_and_explained(kind):
    """入力の重複/箇所数誤りは幾何unionで推測せず、負体積を防いで根拠へ残す。"""
    member = SimpleNamespace(id=uuid4(), name="synthetic", type=kind, bottom_face_policy=None)
    calc, height, depth = ((EstimationService._calc_wall, 3, .2) if kind == "WAL"
                           else (EstimationService._calc_slab, .2, 3))
    result = calc(member, 5, height, depth, [_opening(10), _opening(10)])
    assert result.concrete_volume == 0
    assert result.has_error
    assert any("体積控除は総体積を上限" in reason and "要確認" in reason for reason in result.reasons)


@pytest.mark.parametrize("kind", ["WAL", "SLB"])
@pytest.mark.parametrize("areas,expected_volume", [([15], 0), ([2, 2], 2.2)])
def test_valid_zero_and_quantity_count_are_preserved(kind, areas, expected_volume):
    """面積ちょうどの0は正常、同寸法の複数登録は既存の箇所数契約どおり。"""
    member = SimpleNamespace(id=uuid4(), name="synthetic", type=kind, bottom_face_policy=None)
    calc, height, depth = ((EstimationService._calc_wall, 3, .2) if kind == "WAL"
                           else (EstimationService._calc_slab, .2, 3))
    result = calc(member, 5, height, depth, [_opening(area) for area in areas])
    assert result.concrete_volume == pytest.approx(expected_volume)
    assert not result.has_error


@pytest.mark.parametrize("kind", ["WAL", "SLB"])
def test_full_opening_float_sum_does_not_require_review(kind):
    """3×3面に0.9㎡×10箇所。二進浮動小数の9.000000000000002を超過としない。"""
    member = SimpleNamespace(id=uuid4(), name="synthetic", type=kind, bottom_face_policy=None)
    calc, height, depth = ((EstimationService._calc_wall, 3, .2) if kind == "WAL"
                           else (EstimationService._calc_slab, .2, 3))
    result = calc(member, 3, height, depth, [_opening(.9) for _ in range(10)])
    assert result.concrete_volume == 0
    assert not result.has_error
    assert not any("箇所数を要確認" in reason for reason in result.reasons)


def test_slab_bottom_excluded_still_deducts_opening_volume():
    member = SimpleNamespace(id=uuid4(), name="synthetic", type="SLB", bottom_face_policy="exclude")
    result = EstimationService._calc_slab(member, 5, .2, 3, [_opening(2)])
    assert result.net_area == 0
    assert result.concrete_volume == pytest.approx(2.6)
    assert any("コンクリート開口控除" in reason for reason in result.reasons)


async def _project_member(db, organization, kind, edge_policy):
    project = Project(id=uuid4(), name="Synthetic rule acceptance",
                      organization_id=organization.id,
                      settings={"edge_face_policy": edge_policy})
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    member = Member(id=uuid4(), floor_id=floor.id, name=f"{kind}-synthetic", type=kind,
                    width=5, depth=.2 if kind == "WAL" else 3,
                    height=3 if kind == "WAL" else .2,
                    pos_x=2.5, pos_y=0, pos_z=1.5 if kind == "WAL" else .1)
    db.add_all([project, floor, member])
    await db.commit()
    return project, member


async def _add_opening(db, member, width=1, height=2):
    db.add(Opening(id=uuid4(), member_id=member.id, type="AW", name="synthetic opening",
                   width=width, height=height, area=width * height,
                   offset_x=2, offset_z=.5, is_deducted=width * height > .5))
    await db.commit()


async def _calculate_b(db, project):
    await Spatial.generate_polygons_from_params(db, project.id)
    await Spatial.generate_solids(db, project.id)
    await Spatial.calculate_net_geometries_batch(db, project.id)
    return await Spatial.compute_formwork_breakdown(db, project.id)


@pytest.mark.parametrize("kind", ["WAL", "SLB"])
async def test_excess_opening_sets_review_instead_of_confirming_zero(
    async_db_session, test_organization, kind,
):
    project, member = await _project_member(async_db_session, test_organization, kind, "exclude")
    await _add_opening(async_db_session, member, width=8, height=2)
    await EstimationService.calculate_project(async_db_session, project.id)
    row = (await async_db_session.execute(text(
        "SELECT concrete_volume, needs_review, review_reason FROM members WHERE id = :id"
    ), {"id": member.id})).one()
    assert row.concrete_volume == 0
    assert row.needs_review is True
    assert "開口の寸法・箇所数を要確認" in row.review_reason


@pytest.mark.parametrize("kind", ["WAL", "SLB"])
async def test_adopted_and_saved_concrete_volume_deduct_large_opening(
    async_db_session, test_organization, kind,
):
    """B算出後のA/採用/保存経路でも、3−(1×2×0.2)=2.6m³。"""
    project, member = await _project_member(async_db_session, test_organization, kind, "exclude")
    await _add_opening(async_db_session, member)
    await _calculate_b(async_db_session, project)
    result = await EstimationService.calculate_project(async_db_session, project.id)
    row = next(r for r in result["results"] if r["member_id"] == str(member.id))
    saved = (await async_db_session.execute(
        text("SELECT concrete_volume FROM members WHERE id = :id"), {"id": member.id},
    )).scalar_one()
    assert {"result": row["concrete_volume"], "saved": saved} == pytest.approx(
        {"result": 2.6, "saved": 2.6})


@pytest.mark.parametrize("edge_policy", ["exclude", "include"])
async def test_wall_opening_reveals_are_not_measured_in_standard(
    async_db_session, test_organization, edge_policy,
):
    """開口前後差=1×2×両面=4㎡。外周小口設定で開口見込を加算しない。"""
    project, member = await _project_member(async_db_session, test_organization, "WAL", edge_policy)
    before, _ = await _calculate_b(async_db_session, project)
    await _add_opening(async_db_session, member)
    after, _ = await _calculate_b(async_db_session, project)
    assert before[member.id] - after[member.id] == pytest.approx(4.0)
