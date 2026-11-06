"""明示設定・実寸法入力の受入。期待値は寸法から独立に計算する。"""
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import text

from src.db.models import CalculationReason, Floor, Member, Project
from src.services.estimation_service import EstimationService


def _box_member(kind, run, cross, height, run_position=0, cross_position=0, z=0, swap=False):
    return SimpleNamespace(
        id=uuid4(), name=f"synthetic-{kind}", type=kind,
        width=cross if swap else run, depth=run if swap else cross, height=height,
        pos_x=cross_position if swap else run_position,
        pos_y=run_position if swap else cross_position, pos_z=z,
    )


@pytest.mark.parametrize("swap", [False, True])
@pytest.mark.parametrize("case,expected_deduction,expected_bottom_deduction,expected_gross", [
    ("z_gap", 0, 0, 7.86),
    ("duplicate_columns", 1.8, .36, 7.86),
    ("partial_height", 1.8, 0, 7.86),
    ("partial_width", 1.5, .3, 7.86),
    ("inside_length", 0, 0, 7.68),  # 片方の端が柱に接するので、空いた端 .18 だけ足す
    ("column_and_slab_same_face", 1.8, .36, 7.86),
])
def test_beam_actual_face_coverage_is_xyz_clipped_and_unioned(case, expected_deduction, expected_bottom_deduction, expected_gross, swap):
    """梁5×0.3×0.6: 底＋両側面 7.5㎡＋空いた両端 .3×.6×2=.36。側面は長さ×実重なり高さ、底面は長さ×実重なり幅。"""
    beam = _box_member("GIR", 5, .3, .6, swap=swap)
    column = _box_member("COL", 1.2, 1.2, 1.2, swap=swap)
    adjacent = [column]
    if case == "z_gap":
        column.pos_z = 3
    elif case == "duplicate_columns":
        adjacent.append(_box_member("COL", 1.2, 1.2, 1.2, swap=swap))
    elif case == "partial_height":
        adjacent = [_box_member("COL", 3, 1.2, .3, swap=swap)]  # 側面2×3×0.3=1.8、底面に届かない
    elif case == "partial_width":
        adjacent = [_box_member("COL", 2, .15, 1.2, cross_position=.075, swap=swap)]  # 側面1.2+底面0.3
    elif case == "inside_length":
        adjacent = [_box_member("COL", 1.2, 1.2, 1.2, run_position=3.1, swap=swap)]
    elif case == "column_and_slab_same_face":
        adjacent.append(_box_member("SLB", 1.2, .85, .6, cross_position=.575, swap=swap))
    result = EstimationService._calc_beam(beam, beam.width, beam.height, beam.depth, adjacent)
    assert not result.has_error
    assert result.gross_area == pytest.approx(expected_gross)
    assert result.deduction == pytest.approx(expected_deduction)
    assert result.net_area == pytest.approx(expected_gross - expected_deduction)
    assert result.bottom_formwork["contact_deduction_m2"] == pytest.approx(expected_bottom_deduction)
    assert result.bottom_formwork["net_area_m2"] == pytest.approx(1.5 - expected_bottom_deduction)
    assert result.concrete_volume == pytest.approx(.9)


@pytest.mark.parametrize("width,depth", [(5, .3), (.3, 5)])
# 基準 (1)3)②: 既定は側面 6＋空いた両端 .36。指定した部材だけ底面 1.5 を足す
@pytest.mark.parametrize("policy,expected_area,expected_bottom", [(None, 6.36, 0), ("exclude", 6.36, 0), ("include", 7.86, 1.5)])
def test_fgb_explicit_bottom_policy_preserves_default_and_volume(width, depth, policy, expected_area, expected_bottom):
    member = SimpleNamespace(id=uuid4(), name="FGB-contract", type="FGB", bottom_face_policy=policy)
    result = EstimationService._calc_foundation_beam(member, width, .6, depth)
    assert not result.has_error
    assert result.net_area == pytest.approx(expected_area)
    assert result.gross_area - result.deduction == pytest.approx(expected_area)
    assert result.concrete_volume == pytest.approx(.9)
    bottom = result.bottom_formwork
    assert bottom["net_area_m2"] == pytest.approx(expected_bottom)
    included = policy == "include"
    assert bottom["excluded_area_m2"] == pytest.approx(0 if included else 1.5)
    assert bottom["status"] == ("complete" if included else "excluded")
    if not included:
        assert bottom["reason_codes"] == ["FOUNDATION_BEAM_BOTTOM_NOT_COUNTED"]
        assert any("底面" in reason and "拾わない" in reason for reason in result.reasons)


@pytest.mark.parametrize("state,b_area,expected_adopted,expected_source", [
    ("editable", None, 6.36, "estimation_a"),
    ("editable", 8, 8, "geometry_b"),
    ("manual_lock", 8, 17, "locked"),
    ("approval_lock", None, 17, "estimation_a"),
])
async def test_fgb_policy_saved_reason_adoption_and_lock_contract(
    async_db_session, test_organization, state, b_area, expected_adopted, expected_source,
):
    db = async_db_session
    project = Project(id=uuid4(), name="Synthetic bottom policy", organization_id=test_organization.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    member = Member(id=uuid4(), floor_id=floor.id, name="FGB-contract", type="FGB",
                    width=5, height=.6, depth=.3, pos_x=0, pos_y=0, pos_z=0,
                    bottom_face_policy="exclude", formwork_area=17,
                    formwork_area_sfcgal=b_area, concrete_volume=2, effective_area=17,
                    is_locked=state == "manual_lock", is_locked_by_approval=state == "approval_lock")
    reason = CalculationReason(id=uuid4(), project_id=project.id, member_id=member.id,
                               calculation_type="formwork", rule_applied="saved sentinel",
                               input_values={"sentinel": True}, output_value=17, reasoning="saved sentinel")
    db.add_all([project, floor, member])
    await db.flush()
    db.add(reason)
    await db.commit()

    result = await EstimationService.calculate_project(db, project.id)
    row = result["results"][0]
    assert row["net_area"] == 6.36
    assert row["adopted_area"] == expected_adopted
    assert row["area_source"] == expected_source
    stored = (await db.execute(text(
        "SELECT formwork_area, formwork_area_sfcgal, concrete_volume, effective_area FROM members WHERE id=:id"
    ), {"id": member.id})).one()
    assert stored.formwork_area_sfcgal == b_area
    reasons = (await db.execute(text(
        "SELECT input_values, reasoning FROM calculation_reasons WHERE member_id=:id AND calculation_type='formwork'"
    ), {"id": member.id})).all()
    if state == "editable":
        assert stored.formwork_area == 6.36
        assert stored.concrete_volume == pytest.approx(.9)
        assert stored.effective_area == 6.36
        assert reasons
        assert all(item.input_values["bottom_formwork"]["net_area_m2"] == 0 for item in reasons)
        assert all(item.input_values["bottom_formwork"]["excluded_area_m2"] == 1.5 for item in reasons)
        assert any("拾わない" in item.reasoning for item in reasons)
    else:
        assert tuple(stored) == (17, b_area, 2, 17)
        assert len(reasons) == 1
        assert reasons[0].input_values == {"sentinel": True}
        assert reasons[0].reasoning == "saved sentinel"
