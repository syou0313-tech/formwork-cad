"""合成入力による部材同定・断面引当の独立契約。外部AIは呼ばない。"""
from copy import deepcopy
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from sqlalchemy import select

from src.core.exceptions import ValidationError
from src.db.models import Floor, Member, MemberSchedule, Project
from src.services.ai_vision_service import AIVisionService
from src.services.extraction_validation_service import ExtractionValidationService
from src.services.import_pipeline_service import ImportPipelineService
from src.services.member_schedule_service import MemberScheduleService


def _member(**changes):
    return {"type": "GIR", "name": "G1", "width": 0.4, "depth": 0.7,
            "height": 0.7, "relative_x": 3.0, "relative_y": 3.0,
            "pos_z": 0.0, "direction": "X", "confidence": 0.9, **changes}


def _gate(*members):
    return ExtractionValidationService.validate(
        {"members": list(members), "building_dimensions": {"width": 6, "depth": 6}},
        [0.0, 6.0], [0.0, 6.0])


@pytest.mark.parametrize("changes", [
    {"pos_z": 1.0}, {"direction": "Y"}, {"relative_x": 3.0004},
    {"width": 0.6}, {"properties": {"count": 2}},
])
def test_same_symbol_is_not_sufficient_to_delete_a_member(changes):
    result = _gate(_member(), _member(**changes))
    assert len(result.members_data) == 2
    assert not any(f.code == "W_DUP_MEMBER" for f in result.findings)


def test_conflicting_sections_at_same_location_are_retained_for_review():
    result = _gate(_member(), _member(width=0.6))
    assert any(f.code == "W_DUP_MEMBER_CONFLICT" and f.severity == "review"
               for f in result.findings)
    assert all(m["confidence"] <= 0.5 for m in result.members_data)


def test_exact_duplicate_is_still_removed():
    original = _member()
    result = _gate(original, deepcopy(original))
    assert len(result.members_data) == 1
    assert any(f.code == "W_DUP_MEMBER" for f in result.findings)


def test_unknown_position_is_not_the_origin():
    result = _gate(_member(relative_x=None), _member(relative_x=0.0))
    assert len(result.members_data) == 2


@pytest.mark.parametrize("relative_x,relative_y", [(None, None), (None, 0.0), (0.0, None)])
async def test_matching_schedule_cannot_confirm_unknown_position(relative_x, relative_y):
    result = _gate(_member(type="COL", name="C1", confidence=1.0,
                           relative_x=relative_x, relative_y=relative_y, is_anchor=False))
    row = MemberSchedule(id=uuid4(), symbol="C1", member_type="COL", floor_scope="共通",
                         width=0.6, depth=0.6, confidence=1.0, is_manual=False)
    query_result = Mock()
    query_result.scalars.return_value.all.return_value = [row]
    db = AsyncMock()
    db.execute.return_value = query_result
    members, matched, _ = await MemberScheduleService.apply_to_members(
        db, uuid4(), result.members_data)
    assert matched == 1
    assert members[0]["_schedule_status"] == "matched"
    assert members[0]["confidence"] <= 0.5
    assert "位置" in members[0]["_input_review_reason"]
    assert any(f.code == "W_MEMBER_POSITION_UNKNOWN" and f.severity == "review"
               for f in result.findings)


@pytest.mark.parametrize("changes", [
    {"relative_x": 0.0, "relative_y": 0.0, "is_anchor": False},
    {"relative_x": None, "relative_y": None, "is_anchor": True},
    {"type": "GIR", "relative_x": 3.0, "relative_y": 0.0,
     "from_grid": "X1", "to_grid": "X2", "direction": "X"},
])
def test_explicit_origin_anchor_and_positioned_grid_beam_keep_confidence(changes):
    member = _member(**{"type": "COL", "confidence": 1.0, **changes})
    result = _gate(member)
    assert result.members_data[0]["confidence"] == 1.0
    assert not result.members_data[0].get("_input_review_reason")


def test_span_resolution_alone_does_not_prove_two_dimensional_position():
    member = _member(relative_x=None, relative_y=None, from_grid="X1", to_grid="X2",
                     confidence=1.0)
    resolved = ImportPipelineService._resolve_beam_geometry(member, [0, 6], [0, 6])
    assert resolved["_center_x"] == 3.0
    result = _gate(resolved)
    assert result.members_data[0]["confidence"] <= 0.5
    assert "位置" in result.members_data[0]["_input_review_reason"]


def test_unexpanded_member_count_is_not_silently_one_member():
    result = _gate(_member(type="BEM", properties={"count": 4, "pitch_mm": 1500}))
    assert len(result.members_data) == 1  # 位置を推測した4本の部材を作らない。
    assert any(f.code == "W_MEMBER_COUNT_UNEXPANDED" and f.severity == "review"
               for f in result.findings)
    assert result.members_data[0]["_input_review_reason"]
    assert result.members_data[0]["confidence"] <= 0.5


def test_unresolved_grid_does_not_raise_zero_confidence():
    member = _member(from_grid="X1", to_grid="X9", confidence=0.0)
    result = ImportPipelineService._resolve_beam_geometry(member, [0, 6], [0, 6])
    assert result["confidence"] == 0.0


@pytest.mark.parametrize("changes", [
    {"width": "六百"}, {"width": float("nan")}, {"height": float("inf")},
    {"depth": -0.2}, {"relative_x": True}, {"confidence": 1.5},
    {"properties": {"count": 1.5}},
])
def test_invalid_numeric_input_is_rejected_before_coercion(changes):
    result = _gate(_member(**changes))
    assert result.verdict == "REJECT"
    assert any(f.code == "E_INPUT_NUMBER" for f in result.findings)


async def test_invalid_grid_spacing_cannot_replace_existing_members(
        async_db_session, test_organization, test_user, monkeypatch):
    project, floor = await _project(async_db_session, test_organization, test_user)
    pid, fid = project.id, floor.id
    original = Member(id=uuid4(), floor_id=fid, type="COL", name="既存C",
                      width=0.6, depth=0.6, height=3.0)
    async_db_session.add(original)
    await async_db_session.commit()
    extraction = AIVisionService(api_key=None).mock_extraction()
    extraction["building_dimensions"]["grid_spacings_x"] = ["600mm"]
    monkeypatch.setattr(AIVisionService, "mock_extraction", lambda self: extraction)
    result = await ImportPipelineService.run_import_pipeline(
        db=async_db_session, project_id=pid, floor_id=fid, image_data=b"",
        use_mock=True, mode="replace", run_calculation=False)
    assert result["status"] == "REJECTED"
    assert result["error_code"] == "E_INPUT_NUMBER"
    assert result["data_committed"] is False
    members = (await async_db_session.execute(select(Member).where(Member.floor_id == fid))).scalars().all()
    assert [m.name for m in members] == ["既存C"]


async def _project(db, org, user):
    project = Project(id=uuid4(), organization_id=org.id, name="入力根拠・合成",
                      created_by=user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    db.add_all([project, floor])
    await db.commit()
    return project, floor


@pytest.mark.parametrize("plan_confidence,schedule_confidence", [(0.4, 0.95), (0.95, 0.1), (0.95, 0.0)])
async def test_matching_symbol_does_not_invent_confidence(
        async_db_session, test_organization, test_user, plan_confidence, schedule_confidence):
    project, _ = await _project(async_db_session, test_organization, test_user)
    await MemberScheduleService.save_extracted(async_db_session, project.id, [
        {"symbol": "G1", "member_type": "GIR", "width_mm": 400, "depth_mm": 700,
         "confidence": schedule_confidence}], source_page=12)
    out, matched, _ = await MemberScheduleService.apply_to_members(
        async_db_session, project.id, [_member(confidence=plan_confidence)])
    assert matched == 1
    assert (out[0]["width"], out[0]["depth"], out[0]["height"]) == (0.4, 0.7, 0.7)
    assert out[0]["confidence"] == min(plan_confidence, schedule_confidence)


async def test_import_keeps_plan_read_and_schedule_evidence_separate(
        async_db_session, test_organization, test_user, monkeypatch):
    project, floor = await _project(async_db_session, test_organization, test_user)
    pid, fid = project.id, floor.id
    await MemberScheduleService.save_extracted(async_db_session, pid, [
        {"symbol": "C1", "member_type": "COL", "width_mm": 800, "depth_mm": 900,
         "confidence": 0.2}], source_page=12, floor_scope="1F")
    extraction = AIVisionService(api_key=None).mock_extraction()
    source = next(m for m in extraction["members"] if m["name"] == "C1")
    assert source["width"] == 0.6
    source["confidence"] = 0.85
    monkeypatch.setattr(AIVisionService, "mock_extraction", lambda self: deepcopy(extraction))
    result = await ImportPipelineService.run_import_pipeline(
        db=async_db_session, project_id=pid, floor_id=fid, image_data=b"",
        use_mock=True, mode="append", run_calculation=False, page=3)
    assert result["status"] == "SUCCESS"
    member = (await async_db_session.execute(select(Member).where(
        Member.floor_id == fid, Member.name == "C1"))).scalar_one()
    assert (member.width, member.depth) == (0.8, 0.9)
    assert member.confidence_score == 0.2
    assert member.source_page == 3
    assert member.ai_extracted["plan_read"]["width"] == 0.6
    assert member.ai_extracted["plan_read"]["confidence"] == 0.85
    evidence = member.ai_extracted["schedule_evidence"]
    assert evidence["source_page"] == 12
    assert evidence["confidence"] == 0.2
    assert evidence["dimensions_m"] == {"width": 0.8, "depth": 0.9, "height": None}
    assert evidence["symbol"] == "C1" and evidence["floor_scope"] == "1F"


@pytest.mark.parametrize("symbol,relative_x,relative_y,needs_review", [
    ("C2", None, None, True), ("C2", 0.0, 0.0, False), ("C1", None, None, False),
])
async def test_import_unknown_position_is_distinct_from_explicit_origin_and_anchor(
        async_db_session, test_organization, test_user, monkeypatch,
        symbol, relative_x, relative_y, needs_review):
    project, floor = await _project(async_db_session, test_organization, test_user)
    pid, fid = project.id, floor.id
    await MemberScheduleService.save_extracted(async_db_session, pid, [
        {"symbol": symbol, "member_type": "COL", "width_mm": 600, "depth_mm": 600,
         "confidence": 1.0}], source_page=12, floor_scope="1F")
    extraction = AIVisionService(api_key=None).mock_extraction()
    source = next(m for m in extraction["members"] if m["name"] == symbol)
    source.update(relative_x=relative_x, relative_y=relative_y, height=3.0, confidence=1.0)
    beam = next(m for m in extraction["members"] if m["name"] == "G1")
    beam.update(from_grid="X1", to_grid="X2", direction="X", width=0.4, depth=0.7,
                height=0.7)
    monkeypatch.setattr(AIVisionService, "mock_extraction", lambda self: deepcopy(extraction))
    result = await ImportPipelineService.run_import_pipeline(
        db=async_db_session, project_id=pid, floor_id=fid, image_data=b"",
        use_mock=True, mode="append", run_calculation=False)
    assert result["status"] == "SUCCESS"
    members = {m.name: m for m in (await async_db_session.execute(
        select(Member).where(Member.floor_id == fid))).scalars().all()}
    member = members[symbol]
    assert member.needs_review is True  # 座標の確信と人の確認は独立。
    assert member.confidence_score == (0.5 if needs_review else 1.0)
    assert member.ai_extracted["schedule_status"] == "matched"
    assert member.ai_extracted["input_review_reason"]
    assert member.ai_extracted["plan_read"]["relative_x"] == relative_x
    assert member.ai_extracted["plan_read"]["relative_y"] == relative_y
    assert member.ai_extracted["plan_read"]["confidence"] == 1.0
    if needs_review:
        assert member.relative_x is None and member.relative_y is None
        assert (member.pos_x, member.pos_y) == (0.0, 0.0)  # 仮表示であり、原図の0ではない。
        assert "位置" in member.review_reason
        assert any(w["code"] == "W_MEMBER_POSITION_UNKNOWN" for w in result["warnings"])
    else:
        assert (member.relative_x, member.relative_y) == (0.0, 0.0)
    saved_beam = members["G1"]
    assert (saved_beam.pos_x, saved_beam.pos_y) == (-3.5, 0.0)
    assert (saved_beam.width, saved_beam.depth, saved_beam.height) == (7.0, 0.4, 0.7)
    assert saved_beam.confidence_score == 1.0 and saved_beam.needs_review


async def test_matching_symbol_with_different_member_type_does_not_change_dimensions(
        async_db_session, test_organization, test_user):
    project, _ = await _project(async_db_session, test_organization, test_user)
    await MemberScheduleService.save_extracted(async_db_session, project.id, [
        {"symbol": "G1", "member_type": "COL", "width_mm": 900, "depth_mm": 1000,
         "confidence": 0.95}])
    out, matched, _ = await MemberScheduleService.apply_to_members(
        async_db_session, project.id, [_member()])
    assert matched == 0
    assert (out[0]["width"], out[0]["depth"], out[0]["height"]) == (0.4, 0.7, 0.7)
    assert out[0]["_input_review_reason"]
    assert out[0]["confidence"] <= 0.5


@pytest.mark.parametrize("bad_value", [float("nan"), float("inf"), -600, True, "600mm"])
async def test_invalid_schedule_dimensions_do_not_partially_save(
        async_db_session, test_organization, test_user, bad_value):
    project, _ = await _project(async_db_session, test_organization, test_user)
    with pytest.raises(ValidationError):
        await MemberScheduleService.save_extracted(async_db_session, project.id, [
            {"symbol": "G1", "member_type": "GIR", "width_mm": 400, "depth_mm": 700},
            {"symbol": "C1", "member_type": "COL", "width_mm": bad_value, "depth_mm": 600}])
    rows = (await async_db_session.execute(select(MemberSchedule).where(
        MemberSchedule.project_id == project.id))).scalars().all()
    assert rows == []
