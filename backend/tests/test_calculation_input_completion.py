"""候補の不足を未計算として返し、保存済みB値への復帰を防ぐ。"""
from uuid import uuid4
from datetime import datetime

import pytest
from sqlalchemy import text

from src.db.models import Floor, Member, Project
from src.services.calculation_scope_review import project_calculation_scope
from src.services.calculation_service import CalculationService
from src.services.estimation_service import EstimationService


def test_response_schema_preserves_partial_input_contract():
    from src.api.calculation import CalculationResult
    payload = CalculationResult(
        project_id=str(uuid4()), total_formwork_area=0, total_concrete_volume=0,
        by_floor={}, by_type={}, completion=dict(status="partial", calculated_count=0,
            excluded_count=1, unconfirmed_count=1), details=[dict(
            id=str(uuid4()), name="candidate", type="FGB", floor_name="1F",
            formwork_area=0, concrete_volume=0, calculation_status="excluded",
            missing_fields=["depth"], calculation_errors=["奥行が未入力"],
            input_status={"is_confirmed": False}, area_source="excluded")],
    ).model_dump()
    assert payload["completion"]["status"] == "partial"
    assert payload["details"][0]["missing_fields"] == ["depth"]
    assert payload["details"][0]["input_status"]["is_confirmed"] is False


async def seed(db, organization, user, specifications):
    project = Project(id=uuid4(), organization_id=organization.id, created_by=user.id,
                      name="input completion", settings={"edge_face_policy": "exclude"})
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    members = [Member(**{"id": uuid4(), "floor_id": floor.id, "pos_x": 20*i, "pos_y": 0, "pos_z": 0, **spec})
               for i, spec in enumerate(specifications)]
    db.add_all([project, floor, *members])
    await db.commit()
    return project, members


@pytest.mark.parametrize("width,depth", [(7.4, 0), (0, 7.4)])
async def test_missing_beam_axis_excludes_old_b_then_corrected_dimensions_calculate(
    async_db_session, test_organization, test_user, width, depth,
):
    db = async_db_session
    project, members = await seed(db, test_organization, test_user, [dict(
        type="FGB", name="FG11", width=width, depth=depth, height=3,
        formwork_area=44.4, formwork_area_sfcgal=999, concrete_volume=99)])
    pid, mid = project.id, members[0].id
    before = await CalculationService.calculate_project_formwork(db, pid, save_history=False)
    assert before["total_formwork_area"] == before["total_concrete_volume"] == 0
    assert before["completion"] == dict(status="partial", calculated_count=0, excluded_count=1, unconfirmed_count=0,
                                        provisional_count=0)

    calculated = await EstimationService.calculate_project(db, pid)
    row = calculated["results"][0]
    assert row["has_error"] and row["adopted_area"] == 0
    assert row["area_source"] == "excluded"
    saved = (await db.execute(text("SELECT formwork_area, formwork_area_sfcgal FROM members WHERE id=:mid"),
                              {"mid": mid})).one()
    assert saved.formwork_area == 0 and saved.formwork_area_sfcgal is None

    await db.execute(text("UPDATE members SET width=:w, depth=:d WHERE id=:mid"),
                     {"mid": mid, "w":7.4 if width else .3, "d":.3 if width else 7.4})
    fixed = await EstimationService.calculate_project(db, pid)
    # 基礎梁は側面（基準 (1)3)②）。両側面3×7.4×2=44.4＋空いた両端.3×3×2=1.8。体積0.3×7.4×3=6.66。
    assert fixed["results"][0]["adopted_area"] == 46.2
    assert fixed["results"][0]["concrete_volume"] == 6.66
    assert fixed["completion"] == dict(status="complete", calculated_count=1, excluded_count=0, unconfirmed_count=0,
                                       provisional_count=0)
    read = await CalculationService.calculate_project_formwork(db, pid, save_history=False)
    assert read["total_formwork_area"] == 46.2
    assert read["completion"] == fixed["completion"]


async def test_locked_missing_dimensions_are_excluded_without_rewriting_saved_value(
    async_db_session, test_organization, test_user,
):
    db = async_db_session
    project, members = await seed(db, test_organization, test_user, [dict(
        type="FGB", name="manual FG", width=7.4, depth=0, height=3,
        is_locked=True, is_confirmed=True, formwork_area=44.4, concrete_volume=0)])
    result = await EstimationService.calculate_project(db, project.id)
    assert result["results"][0]["adopted_area"] == 0
    assert result["completion"]["excluded_count"] == 1
    assert (await db.execute(text("SELECT formwork_area FROM members WHERE id=:mid"),
                            {"mid":members[0].id})).scalar_one() == 44.4
    scope = await project_calculation_scope(db, project)
    assert "MISSING_REQUIRED_DIMENSIONS" in {i["code"] for i in scope["issues"]}
    assert not scope["summary"]["can_approve"]


async def test_special_zero_axes_still_count_in_partial_subtotal(
    async_db_session, test_organization, test_user,
):
    db = async_db_session
    project, _ = await seed(db, test_organization, test_user, [
        dict(type="JTK", name="hole", width=1, depth=2, height=0),
        dict(type="YDS", name="step", width=0, depth=2, height=.5),
        dict(type="LAS", name="lath", width=2, depth=0, height=1),
        dict(type="FGB", name="incomplete", width=7.4, depth=0, height=3),
    ])
    result = await EstimationService.calculate_project(db, project.id)
    assert result["completion"] == dict(status="partial", calculated_count=3, excluded_count=1, unconfirmed_count=0,
                                        provisional_count=0)
    assert sum(r["adopted_area"] for r in result["results"]) == pytest.approx(9.28, abs=1e-12)
    read = await CalculationService.calculate_project_formwork(db, project.id, save_history=False)
    assert read["total_formwork_area"] == 9.28
    assert read["completion"] == result["completion"]


async def test_high_confidence_ai_is_reported_as_unconfirmed_candidate(
    async_db_session, test_organization, test_user,
):
    db = async_db_session
    project, _ = await seed(db, test_organization, test_user, [dict(
        # 床から立つ柱（中心 1.5）。読みのある部材の中心を 0 のまま置くと「天端を読めないまま 0」で計算から外れる
        # （2026-11-28・W4 の (3)・tests/test_unknown_top_gate.py）。この試験が見るのは未確認の候補の数え方
        type="COL", name="AI C1", width=1, depth=1, height=3, pos_z=1.5,
        confidence_score=.99, is_confirmed=True,
        ai_extracted={"plan_read":{"name":"AI C1","type":"COL"},"height_source":"declared"})])
    result = await EstimationService.calculate_project(db, project.id)
    member_completion = {key: value for key, value in result["completion"].items()
                         if key != "drawing_coverage"}
    assert member_completion == dict(status="partial", calculated_count=1, excluded_count=0, unconfirmed_count=1,
                                 provisional_count=0)
    assert result["completion"]["drawing_coverage"]["status"] == "partial"
    assert any("出典" in issue for issue in result["completion"]["drawing_coverage"]["issues"])
    read = await CalculationService.calculate_project_formwork(db, project.id, save_history=False)
    assert read["completion"] == result["completion"]
    scope = await project_calculation_scope(db, project)
    assert "INPUT_REVIEW_REQUIRED" in {i["code"] for i in scope["issues"]}


async def test_server_confirmation_survives_sql_read_paths_then_expires_on_dimension_change(
    async_db_session, test_organization, test_user,
):
    from src.services.member_input_review import confirm_input
    db = async_db_session
    project, members = await seed(db, test_organization, test_user, [dict(
        type="COL", name="reviewed C1", width=1, depth=1, height=3,
        ai_extracted={"input_evidence":{"variable_height":{"source_text":"可変高さ"}}},
        properties={"input_review":{"basis":"custom", "note":"図面断面と照合",
            "dimensions_checked":True,"position_checked":True,
            "level_value_m":0,"level_reference":"center","level_datum":"floor",
            "shape_note":"一定断面の区間として採用し別途検算"}})])
    member = members[0]
    confirm_input(member, test_user.id, project.quantity_basis)
    await db.commit()
    result = await EstimationService.calculate_project(db, project.id)
    assert result["completion"]["unconfirmed_count"] == 0
    read = await CalculationService.calculate_project_formwork(db, project.id, save_history=False)
    assert read["details"][0]["input_status"]["is_confirmed"]
    scope = await project_calculation_scope(db, project)
    codes = {i["code"] for i in scope["issues"]}
    assert "VARIABLE_HEIGHT_FORMULA" in codes
    assert "INPUT_REVIEW_REQUIRED" not in codes

    await db.execute(text("UPDATE members SET width=1.2 WHERE id=:mid"), {"mid":member.id})
    changed = await CalculationService.calculate_project_formwork(db, project.id, save_history=False)
    assert changed["completion"]["unconfirmed_count"] == 1
    assert not changed["details"][0]["input_status"]["is_confirmed"]


async def test_stale_manual_project_is_partial_without_inventing_unconfirmed_members(
    async_db_session, test_organization, test_user,
):
    db = async_db_session
    project, _ = await seed(db, test_organization, test_user, [dict(
        type="COL", name="manual C1", width=1, depth=1, height=3,
        formwork_area=12, concrete_volume=3)])
    project.calculation_stale_at = datetime.utcnow()
    await db.commit()
    read = await CalculationService.calculate_project_formwork(db, project.id, save_history=False)
    assert read["completion"] == dict(status="partial", calculated_count=1, excluded_count=0, unconfirmed_count=0,
                                      provisional_count=0)
    calculated = await EstimationService.calculate_project(db, project.id)
    assert calculated["completion"] == read["completion"]


@pytest.mark.parametrize("mode", ["net", "diff"])
async def test_net_comparison_cannot_restore_excluded_member(
    async_db_session, test_organization, test_user, monkeypatch, mode,
):
    from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2
    db = async_db_session
    project, members = await seed(db, test_organization, test_user, [dict(
        type="FGB", name="incomplete", width=7.4, depth=0, height=3,
        formwork_area=44.4, formwork_area_sfcgal=999, concrete_volume=0)])
    async def old_geometry(*args, **kwargs):
        return {members[0].id: 999}
    monkeypatch.setattr(SpatialCalculationServiceV2, "compute_formwork_areas", old_geometry)
    result = await CalculationService.get_formwork_report(db, project.id, mode)
    net = result["net"] if mode == "diff" else result
    assert net["total_formwork_area"] == 0
    assert net["details"][0]["calculation_status"] == "excluded"
    assert result["completion"]["excluded_count"] == 1


@pytest.mark.parametrize("locked,frozen", [(True, False), (False, True)])
async def test_held_null_volume_is_not_calculated_or_replaced(
    async_db_session, test_organization, test_user, locked, frozen,
):
    db = async_db_session
    project, members = await seed(db, test_organization, test_user, [dict(
        type="COL", name="held missing volume", width=1, depth=1, height=1,
        is_locked=locked, is_locked_by_approval=frozen, formwork_area=4,
        formwork_area_sfcgal=4, concrete_volume=None)])
    result = await EstimationService.calculate_project(db, project.id)
    row = result["results"][0]
    assert row["calculation_status"] == "excluded" and row["has_error"]
    assert any("保存された体積がありません" in reason for reason in row["reasons"])
    assert result["completion"]["status"] == "partial"
    assert result["summary"]["total_formwork"] == result["summary"]["total_concrete"] == 0
    saved = (await db.execute(text("SELECT formwork_area, concrete_volume FROM members WHERE id=:id"),
                              {"id":members[0].id})).one()
    assert saved.formwork_area == 4 and saved.concrete_volume is None
