"""MLIT R5 第4編第2章第2節1(2)3: 開口見込の独立した製品回帰。

壁は5×3×0.2m、外周小口include。開口なしの側面は2×5×3+2×0.2×3=31.2㎡。
円形だけ厳密円と多角形近似の差、最終0.01㎡丸めを合わせて絶対0.01㎡を許容する。
"""
from math import pi
from uuid import uuid4

import pytest
from sqlalchemy import text

from src.db.models import Member, Opening
from src.services.calculation_constants import CalculationMode
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial

from test_rule_acceptance import _project_member


@pytest.fixture
async def wall_case(async_db_session, test_organization):
    return await _project_member(async_db_session, test_organization, "WAL", "include")


async def _opening(db, member, width=1, height=2, x=2, z=.5, *, circle=False):
    opening = Opening(
        id=uuid4(), member_id=member.id, type="AW", name="synthetic reveal",
        width=width, height=height, offset_x=x, offset_z=z,
        area=pi * (width / 2) ** 2 if circle else width * height,
        shape="circle" if circle else "rect", diameter=width if circle else None,
    )
    db.add(opening)
    await db.commit()
    return opening


async def _calculate(db, project, mode=CalculationMode.STANDARD):
    await Spatial.generate_polygons_from_params(db, project.id)
    await Spatial.generate_solids(db, project.id)
    await Spatial.calculate_net_geometries_batch(db, project.id)
    return await Spatial.compute_formwork_breakdown(db, project.id, mode)


async def test_large_rectangular_reveal_is_excluded_and_saved(async_db_session, wall_case):
    project, wall = wall_case
    await _opening(async_db_session, wall)
    areas, breakdown = await _calculate(async_db_session, project)
    assert areas[wall.id] == 27.2  # 31.2 - 1*2*2。見込0.8は加えない。
    assert breakdown[str(wall.id)]["opening_reveal_excluded_area"] == .8
    await Spatial.calculate_formwork_areas(async_db_session, project.id)
    reason = (await async_db_session.execute(text("""
        SELECT input_values, reasoning FROM calculation_reasons
        WHERE member_id = :id AND calculation_type = 'formwork_b'
        ORDER BY created_at DESC, id DESC LIMIT 1
    """), {"id": wall.id})).one()
    assert reason.input_values["opening_reveal_excluded_area"] == .8
    assert "開口見込 0.8㎡" in reason.reasoning


@pytest.mark.parametrize("width,height,reveal", [(.7, .7, .28), (1, .5, .20)],
                         ids=["below-half", "at-half"])
async def test_small_opening_restores_main_faces_without_adding_reveals(
    async_db_session, wall_case, width, height, reveal,
):
    project, wall = wall_case
    await _opening(async_db_session, wall, width, height)
    areas, breakdown = await _calculate(async_db_session, project)
    assert areas[wall.id] == 31.2
    assert breakdown[str(wall.id)]["opening_reveal_excluded_area"] == reveal
    assert breakdown[str(wall.id)]["small_opening_addback"] == pytest.approx(width * height * 2)


async def test_separate_openings_sum_their_reveals_once(async_db_session, wall_case):
    project, wall = wall_case
    await _opening(async_db_session, wall, 1, 2, x=.5)
    await _opening(async_db_session, wall, 1, 1, x=3)
    areas, breakdown = await _calculate(async_db_session, project)
    assert areas[wall.id] == 25.2  # 31.2 - 2*(2+1)
    assert breakdown[str(wall.id)]["opening_reveal_excluded_area"] == 1.2


async def test_circle_reveal_is_excluded_with_documented_geometric_tolerance(
    async_db_session, wall_case,
):
    project, wall = wall_case
    await _opening(async_db_session, wall, 1.2, 1.2, circle=True)
    areas, breakdown = await _calculate(async_db_session, project)
    expected = 31.2 - 2 * pi * .6 ** 2
    assert areas[wall.id] == pytest.approx(expected, abs=.01)
    # 現行Bで集計候補となる見込だけが除外される。円周全体には水平に近い面も
    # あるため、見込の内訳を厳密円周×壁厚そのものとは置かない。
    excluded = breakdown[str(wall.id)]["opening_reveal_excluded_area"]
    assert 0 < excluded <= 2 * pi * .6 * .2 + .01


async def _set_opening_box(db, opening, left, right, height=2, z=.5):
    """既存の形状と所属を切り分けるため、合成開口を独立SQLで構成する。"""
    await db.execute(text("""
        UPDATE openings SET geometry = ST_Translate(
            ST_Extrude(ST_MakeEnvelope(:left, -0.5, :right, 0.5, 0), 0, 0, :height),
            0, 0, :z)
        WHERE id = :id
    """), {"id": opening.id, "left": left, "right": right, "height": height, "z": z})
    await db.commit()


async def test_other_walls_opening_does_not_classify_target_cavity_as_a_reveal(
    async_db_session, wall_case,
):
    project, wall = wall_case
    owner = Member(id=uuid4(), floor_id=wall.floor_id, type="WAL", name="other wall",
                   width=5, depth=.2, height=3, pos_x=12.5, pos_y=0, pos_z=1.5)
    async_db_session.add(owner)
    await async_db_session.commit()
    foreign = await _opening(async_db_session, owner)
    # 開口の所属は別壁。形状だけを対象壁の内部へ置く。
    await _set_opening_box(async_db_session, foreign, 2, 3)
    await _calculate(async_db_session, project)
    # 対象壁には開口登録がないが、別理由で同じ形の切除済み面を持つ合成状態。
    # 元外周だけでは「別壁の開口を使った誤判定」を検出できないので、新生面を作る。
    await async_db_session.execute(text("""
        UPDATE members SET net_geometry = ST_3DDifference(
            solid_geometry, (SELECT geometry FROM openings WHERE id = :opening_id))
        WHERE id = :member_id
    """), {"member_id": wall.id, "opening_id": foreign.id})
    await async_db_session.commit()
    areas, breakdown = await Spatial.compute_formwork_breakdown(async_db_session, project.id)
    assert areas[wall.id] == 28.0  # 31.2 - 主面4 + 別理由の新生側面0.8
    assert breakdown[str(wall.id)]["opening_reveal_excluded_area"] == 0


async def test_outside_opening_touching_original_end_face_does_not_remove_it(
    async_db_session, wall_case,
):
    project, wall = wall_case
    opening = await _opening(async_db_session, wall, height=3, x=5, z=0)
    # 壁はX=[0,5], Z=[0,3]。開口は端面全体を外から覆うが、体積交差はない。
    await _set_opening_box(async_db_session, opening, 5, 6, height=3, z=0)
    areas, breakdown = await _calculate(async_db_session, project)
    assert areas[wall.id] == 31.2
    assert breakdown[str(wall.id)]["opening_reveal_excluded_area"] == 0
    bounds = (await async_db_session.execute(text("""
        SELECT ST_XMin(geometry), ST_XMax(geometry), ST_ZMin(geometry), ST_ZMax(geometry)
        FROM openings WHERE id = :id
    """), {"id": opening.id})).one()
    assert tuple(bounds) == (5, 6, 0, 3)  # ensure_wktで外側接触条件が作り替えられていない。


async def test_net_mode_keeps_previous_rectangular_reveal_quantity(async_db_session, wall_case):
    project, wall = wall_case
    await _opening(async_db_session, wall)
    areas, breakdown = await _calculate(async_db_session, project, CalculationMode.NET)
    assert areas[wall.id] == 28.0  # 31.2 - 主面4 + 見込0.8（既存NET契約）
    assert breakdown[str(wall.id)]["opening_reveal_excluded_area"] == 0


async def test_full_wall_opening_saves_zero_and_a_reason(async_db_session, wall_case):
    project, wall = wall_case
    wall.formwork_area_sfcgal = 99  # 古い値を残す不具合も検出する。
    await _opening(async_db_session, wall, width=5, height=3, x=0, z=0)
    await _calculate(async_db_session, project)
    await Spatial.calculate_formwork_areas(async_db_session, project.id)
    row = (await async_db_session.execute(text("""
        SELECT formwork_area_sfcgal, ST_IsEmpty(net_geometry) AS is_empty,
               EXISTS(SELECT 1 FROM calculation_reasons cr
                      WHERE cr.member_id = m.id AND cr.calculation_type = 'formwork_b'
                        AND cr.output_value = 0 AND cr.reasoning IS NOT NULL) AS has_reason
        FROM members m WHERE m.id = :id
    """), {"id": wall.id})).one()
    assert row.formwork_area_sfcgal == 0
    assert row.is_empty is True
    assert row.has_reason is True
