"""Quantity safety gates with synthetic rows; never needs a live database."""

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from src.services.calculation_service import CalculationService
from src.services.import_pipeline_service import ImportPipelineService
from src.services.member_input_requirements import missing_required_dimensions
from src.services.quantity_read_service import ProjectNotCalculatedError, QuantityReadService, adopt


@pytest.fixture(autouse=True)
def numeric_gate_without_drawing_inventory(monkeypatch):
    """This suite models quantity rows only; real page inventory is tested separately."""
    async def passthrough(db, project_id, completion):
        return completion
    monkeypatch.setattr("src.services.drawing_coverage_review.apply_project_coverage", passthrough)


def member(**changes):
    values = dict(
        id=uuid4(),
        floor_id=uuid4(),
        floor_name="1F",
        name="SYNTHETIC",
        type="COL",
        width=1.0,
        depth=1.0,
        height=1.0,
        pos_x=0.0,
        pos_y=0.0,
        pos_z=0.0,
        properties={},
        ai_extracted={},
        is_confirmed=False,
        needs_review=False,
        review_reason=None,
        review_source=None,
        confidence_score=1.0,
        is_locked=False,
        is_locked_by_approval=False,
        grid_id_x=None,
        grid_id_y=None,
        offset_x=0.0,
        offset_y=0.0,
        offset_z=0.0,
        formwork_type="NORMAL",
        location_type="ABOVE_GROUND",
        bottom_face_policy=None,
        source_drawing_id=None,
        source_page=None,
        source_bbox=None,
        quantity_basis="design",
        calculation_stale_at=None,
        a_reason_type=None,
        a_reason=None,
        b_error_reason=None,
        geometry_wkt=None,
        formwork_area=4.0,
        formwork_area_sfcgal=4.0,
        concrete_volume=1.0,
        area_source="geometry_b",
    )
    values.update(changes)
    return SimpleNamespace(**values, _mapping=values)


@pytest.mark.parametrize("volume", [None, -1.0, float("nan"), float("inf")])
@pytest.mark.parametrize("lock", ["none", "manual", "approval"])
async def test_missing_or_invalid_saved_volume_cannot_be_calculated(volume, lock):
    row = member(
        concrete_volume=volume, is_locked=lock == "manual", is_locked_by_approval=lock == "approval"
    )
    db = AsyncMock()
    db.execute.return_value = SimpleNamespace(fetchall=lambda: [row])
    result = await CalculationService.calculate_project_formwork(db, uuid4(), save_history=False)
    assert result["completion"] == dict(
        status="partial", calculated_count=0, excluded_count=1, unconfirmed_count=0,
        provisional_count=0,
    )
    detail = result["details"][0]
    assert detail["calculation_status"] == detail["area_source"] == "excluded"
    assert detail["calculation_errors"] == (
        ["保存された体積がありません"] if volume is None else ["保存された体積が不正です"]
    )
    assert result["total_formwork_area"] == result["total_concrete_volume"] == 0
    sql = str(db.execute.call_args.args[0])
    assert "COALESCE(m.concrete_volume" not in sql
    assert sql.lstrip().startswith("SELECT")
    db.commit.assert_not_called()


@pytest.mark.parametrize("volume", [0.0, 0.001, 1.234])
async def test_real_saved_zero_and_three_decimal_volume_remain_calculated(volume):
    row = member(concrete_volume=volume)
    db = AsyncMock()
    db.execute.return_value = SimpleNamespace(fetchall=lambda: [row])
    result = await CalculationService.calculate_project_formwork(db, uuid4(), save_history=False)
    assert result["completion"]["status"] == "complete"
    assert result["details"][0]["calculation_status"] == "calculated"
    assert result["total_concrete_volume"] == volume
    assert result["total_formwork_area"] == 4.0


@pytest.mark.parametrize("kind", ["COL", "JTK"])
@pytest.mark.parametrize("locked", [False, True])
@pytest.mark.parametrize("volume", [None, 0.0, 0.001])
def test_adoption_preserves_missing_volume_separately_from_real_zero(kind, locked, volume):
    row = member(type=kind, is_locked=locked, concrete_volume=volume)
    assert adopt(row)[1] == volume


@pytest.mark.parametrize("lock", ["none", "manual", "approval"])
@pytest.mark.parametrize("missing_area", [False, True])
async def test_exports_reject_unsaved_volume_instead_of_silently_exporting_zero(lock, missing_area):
    row = member(
        concrete_volume=None,
        is_locked=lock == "manual",
        is_locked_by_approval=lock == "approval",
        formwork_area=None if missing_area else 4.0,
        formwork_area_sfcgal=None if missing_area else 4.0,
    )
    db = AsyncMock()
    db.execute.side_effect = [
        SimpleNamespace(fetchall=lambda: [row]),
        SimpleNamespace(fetchall=lambda: [row]),
        SimpleNamespace(
            one=lambda: SimpleNamespace(
                settings={}, calculation_stale_at=None, calculation_stale_reason=None
            )
        ),
    ]
    with pytest.raises(ProjectNotCalculatedError) as caught:
        await QuantityReadService.read_project_quantities(db, uuid4())
    assert caught.value.code == "PROJECT_NOT_CALCULATED"
    assert caught.value.details["missing_count"] == 1
    assert caught.value.details["locked_count"] == (lock == "manual")
    assert caught.value.details["approval_frozen_count"] == (lock == "approval")
    assert db.execute.await_count == 3
    db.commit.assert_not_called()


@pytest.mark.parametrize("kind", ["GIR", "BEM", "FGB"])
@pytest.mark.parametrize("direction", [None, "diagonal", "Z"])
@pytest.mark.parametrize("length", [None, 7.4])
def test_grid_labels_cannot_bypass_unresolved_beam_direction(kind, direction, length):
    row = dict(
        type=kind,
        width=0.4,
        depth=0.6,
        height=0.6,
        direction=direction,
        from_grid="X1",
        to_grid="X2",
        length_m=length,
        confidence=1.0,
    )
    result = ImportPipelineService._resolve_beam_geometry(row, [0.0, 7.4], [0.0, 7.4])
    assert result["width"] == 0.4 and result["depth"] == 0 and result["height"] == 0.6
    assert missing_required_dimensions(
        kind, result["width"], result["depth"], result["height"]
    ) == ["depth"]
    assert set(result["input_evidence"]["unresolved_fields"]) == {"length", "direction"}
    assert result["confidence"] <= 0.5


@pytest.mark.parametrize("direction", ["X", "Y"])
@pytest.mark.parametrize("length", [None, 3.25])
def test_unresolved_grid_uses_only_explicit_length_never_section_depth(direction, length):
    row = dict(
        type="FGB",
        width=0.4,
        depth=0.6,
        height=0.6,
        direction=direction,
        from_grid="X1",
        to_grid="X9",
        length_m=length,
        confidence=0.0,
    )
    result = ImportPipelineService._resolve_beam_geometry(row, [0.0, 7.4], [0.0, 7.4])
    expected = (0.4, 0.0) if length is None else ((3.25, 0.4) if direction == "X" else (0.4, 3.25))
    assert (result["width"], result["depth"]) == expected
    assert result["height"] == 0.6 and result["confidence"] == 0.0


@pytest.mark.parametrize("direction", ["X", "Y"])
def test_resolved_grid_preserves_section_and_exact_span(direction):
    row = dict(
        type="FGB",
        width=0.4,
        depth=0.6,
        height=0.6,
        direction=direction,
        from_grid="X1",
        to_grid="X2",
        confidence=1.0,
    )
    result = ImportPipelineService._resolve_beam_geometry(row, [0.0, 7.4], [0.0, 7.4])
    assert (result["width"], result["depth"]) == ((7.4, 0.4) if direction == "X" else (0.4, 7.4))
    assert result["height"] == 0.6


async def test_generic_excel_and_csv_render_missing_volume_as_blank_not_zero():
    import csv
    from io import BytesIO

    from openpyxl import load_workbook

    from src.services.export_service import ExportService

    missing = member(name="UNSAVED", concrete_volume=None)
    valid = member(name="SAVED", concrete_volume=0.001)
    db = AsyncMock()
    db.execute.return_value = SimpleNamespace(fetchall=lambda: [missing, valid])
    result = await CalculationService.calculate_project_formwork(db, uuid4(), save_history=False)
    assert result["total_formwork_area"] == 4.0 and result["total_concrete_volume"] == 0.001
    assert result["completion"]["status"] == "partial"
    book = load_workbook(BytesIO(ExportService.export_excel(result).getvalue()), data_only=True)
    rows = list(book["Details"].values)
    headings = rows[0]
    row = next(row for row in rows[1:] if row[headings.index("name")] == "UNSAVED")
    assert row[headings.index("formwork_area")] is None
    assert row[headings.index("concrete_volume")] is None
    content = "\n".join(
        str(value)
        for sheet in book
        for cells in sheet.values
        for value in cells
        if value is not None
    )
    assert "未確定" in content and "保存された体積がありません" in content
    csv_rows = list(csv.DictReader(ExportService.export_csv(result)))
    row = next(row for row in csv_rows if row["name"] == "UNSAVED")
    assert row["formwork_area"] == row["concrete_volume"] == ""
    assert "保存された体積がありません" in row["計算状態・理由"]


def scope_row(**changes):
    values = dict(member(**changes)._mapping)
    values.update(
        id=str(values["id"]),
        elevation=0.0,
        geometry_hash="current",
        has_solid=True,
        obsolete_hash=False,
        outside_shape=False,
        b_breakdown={},
        opening_count=0,
        circle_count=0,
        input_digest="synthetic",
        openings_digest="synthetic",
        reasons_digest="synthetic",
    )
    return values


@pytest.mark.parametrize("locked", [False, True])
@pytest.mark.parametrize("confirmed", [False, True])
@pytest.mark.parametrize("volume", [None, -1.0, float("nan"), float("inf")])
def test_approval_scope_rejects_missing_or_invalid_volume_even_if_locked_or_confirmed(
    locked,
    confirmed,
    volume,
):
    from src.services.calculation_scope_review import build_scope_review

    project = SimpleNamespace(
        id=uuid4(),
        quantity_basis="design",
        settings={},
        calculation_stale_at=None,
        calculation_stale_reason=None,
    )
    result = build_scope_review(
        project, [scope_row(concrete_volume=volume, is_locked=locked, is_confirmed=confirmed)]
    )
    assert "QUANTITY_UNAVAILABLE" in {issue["code"] for issue in result["issues"]}
    assert result["summary"]["can_approve"] is False


@pytest.mark.parametrize("locked", [False, True])
def test_approval_scope_rejects_beam_with_unresolved_length_even_if_marked_confirmed(locked):
    from src.services.calculation_scope_review import build_scope_review

    candidate = dict(
        type="FGB",
        width=0.4,
        depth=0.6,
        height=0.6,
        direction=None,
        from_grid="X1",
        to_grid="X2",
        confidence=1.0,
    )
    ImportPipelineService._resolve_beam_geometry(candidate, [0.0, 7.4], [0.0, 7.4])
    project = SimpleNamespace(
        id=uuid4(),
        quantity_basis="design",
        settings={},
        calculation_stale_at=None,
        calculation_stale_reason=None,
    )
    row = scope_row(
        type="FGB",
        width=candidate["width"],
        depth=candidate["depth"],
        height=candidate["height"],
        is_locked=locked,
        is_confirmed=True,
    )
    result = build_scope_review(project, [row])
    assert "MISSING_REQUIRED_DIMENSIONS" in {issue["code"] for issue in result["issues"]}
    assert result["summary"]["can_approve"] is False


def test_legacy_ambiguous_ai_candidate_cannot_approve_by_boolean_confirmation_alone():
    from src.services.calculation_scope_review import build_scope_review

    project = SimpleNamespace(
        id=uuid4(),
        quantity_basis="design",
        settings={},
        calculation_stale_at=None,
        calculation_stale_reason=None,
    )
    row = scope_row(
        type="FGB",
        width=0.4,
        depth=0.6,
        height=0.6,
        is_confirmed=True,
        ai_extracted={
            "plan_read": {"from_grid": "X1", "to_grid": "X2", "direction": None},
            "input_evidence": {"unresolved_fields": ["length", "direction"]},
        },
    )
    result = build_scope_review(project, [row])
    assert "INPUT_REVIEW_REQUIRED" in {issue["code"] for issue in result["issues"]}
    assert result["summary"]["can_approve"] is False


@pytest.mark.parametrize(
    "case", ["missing_volume", "missing_dimension", "mixed", "unconfirmed", "valid_zero"]
)
async def test_project_list_uses_same_quantity_gate_instead_of_independent_sum(case):
    from datetime import datetime

    from src.api.projects import list_projects

    row = member(concrete_volume=0.0 if case == "valid_zero" else 1.0)
    if case in ("missing_volume", "mixed"):
        row = member(concrete_volume=None)
    elif case == "missing_dimension":
        row = member(depth=0.0, formwork_area=999.0, concrete_volume=99.0)
    elif case == "unconfirmed":
        # Ordinary unconfirmed preview differs from unresolved correspondence, which is now excluded.
        row = member(ai_extracted={"input_evidence": {"unresolved_fields": []}})
    rows = [row] + ([member(name="VALID", concrete_volume=0.001)] if case == "mixed" else [])
    project = SimpleNamespace(
        id=uuid4(),
        name="SYNTHETIC",
        description=None,
        created_at=datetime.now(),
        floors=[SimpleNamespace(members=rows)],
        quantity_basis="design",
        related_project_id=None,
        calculation_stale_at=None,
        calculation_stale_reason=None,
    )
    db = AsyncMock()
    db.execute.side_effect = [
        SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [project])),
        SimpleNamespace(fetchall=lambda: rows),
    ]
    result = (await list_projects(db=db, current_user=None, org_id=uuid4()))["projects"][0]
    if case in ("missing_volume", "missing_dimension"):
        assert result["calculation_status"] == "not_calculated"
        assert result["total_formwork_area"] is None and result["total_concrete_volume"] is None
    elif case == "mixed":
        assert result["calculation_status"] == "partial"
        assert result["total_formwork_area"] == 4.0 and result["total_concrete_volume"] == 0.001
        assert result["completion"]["excluded_count"] == 1
    elif case == "unconfirmed":
        assert result["calculation_status"] == "partial"
        assert result["completion"]["unconfirmed_count"] == 1
    else:
        assert result["calculation_status"] == "calculated"
        assert result["total_concrete_volume"] == 0.0
    db.commit.assert_not_called()


@pytest.mark.parametrize("locked,frozen", [(True, False), (False, True)])
@pytest.mark.parametrize("volume", [None, float("inf"), float("nan"), -1.0, 0.0])
async def test_recalculation_response_cannot_invent_held_volume(
    locked, frozen, volume, monkeypatch
):
    import src.services.estimation_service as service
    from src.services.formwork_result import FormworkResult

    row = member(concrete_volume=volume, is_locked=locked, is_locked_by_approval=frozen)
    settings = SimpleNamespace(settings={}, quantity_basis="design", calculation_stale_at=None)
    db = AsyncMock()

    async def execute(sql, *args, **kwargs):
        query = str(sql)
        if "SELECT m.id, m.name" in query:
            return SimpleNamespace(fetchall=lambda: [row])
        if "SELECT o.member_id" in query:
            return SimpleNamespace(fetchall=lambda: [])
        if "AS plan_wkt" in query:  # 壁付きの梁の上面の読み（2026-11-28）。この形に壁付きの梁は無い
            return SimpleNamespace(fetchall=lambda: [])
        if "SELECT settings, quantity_basis" in query:
            return SimpleNamespace(fetchone=lambda: settings)
        return SimpleNamespace(scalar=lambda: True)

    db.execute.side_effect = execute
    monkeypatch.setattr(
        service.EstimationService,
        "_calc_column",
        # 積算式 A の代わり。2026-11-11 から呼び出しが案件の設定 column_through を名前つきで渡す
        lambda *a, **k: FormworkResult(
            member_id=str(row.id),
            member_name=row.name,
            member_type="COL",
            gross_area=4.0,
            deduction=0.0,
            net_area=4.0,
            concrete_volume=1.0,
            reasons=["synthetic formula"],
        ),
    )
    monkeypatch.setattr(service, "_apply_concrete_geometry", lambda *a: {})
    # 最下階の柱の決め（2026-11-14）は DB の部材の置かれ方を読む。この試験の DB はまねなので、決め無しを返す
    monkeypatch.setattr("src.services.lowest_column_records.project_decisions",
                        AsyncMock(return_value=({}, "standard", {})))
    summary = AsyncMock(return_value={})
    monkeypatch.setattr(service, "build_summary", summary)
    result = await service.EstimationService.calculate_project(db, uuid4())
    detail = result["results"][0]
    if volume == 0.0:
        assert detail["calculation_status"] == "calculated" and detail["concrete_volume"] == 0.0
    else:
        assert detail["calculation_status"] == "excluded" and detail["area_source"] == "excluded"
        assert detail["has_error"] is True and any("保存された体積" in r for r in detail["reasons"])
        assert result["completion"]["status"] == "partial"
        assert summary.call_args.kwargs["results"] == []
        assert summary.call_args.kwargs["members"] == []
    assert row.concrete_volume is volume  # Mock source was never replaced with a computed value.


@pytest.mark.parametrize("volume", [float("inf"), float("nan"), -1.0])
async def test_nonfinite_saved_volume_is_excluded_without_export_rounding_exception(
    volume, monkeypatch
):
    import src.services.quantity_read_service as service

    row = member(concrete_volume=volume)
    db = AsyncMock()
    db.execute.side_effect = [
        SimpleNamespace(fetchall=lambda: [row]),
        SimpleNamespace(fetchall=lambda: [row]),
        SimpleNamespace(
            one=lambda: SimpleNamespace(
                settings={}, calculation_stale_at=None, calculation_stale_reason=None
            )
        ),
    ]
    monkeypatch.setattr(
        service.QuantityReadService, "_fetch_reasons", AsyncMock(return_value=({}, set(), {}))
    )
    summary = AsyncMock(return_value={})
    monkeypatch.setattr(service, "build_summary", summary)
    result = await service.QuantityReadService.read_project_quantities(db, uuid4())
    assert result["results"][0]["calculation_status"] == "excluded"
    assert "保存された体積が不正です" in result["results"][0]["calculation_errors"]
    assert result["completion"]["status"] == "partial"
    assert summary.call_args.kwargs["results"] == []
    db.commit.assert_not_called()


@pytest.mark.parametrize("area", [-1.0, float("inf"), float("nan"), 0.0])
async def test_unlocked_saved_geometry_area_cannot_bypass_recalculation_gate(area, monkeypatch):
    # 最下階の柱の決め（2026-11-14）は DB の部材の置かれ方を読む。この試験の DB はまねなので、決め無しを返す
    monkeypatch.setattr("src.services.lowest_column_records.project_decisions",
                        AsyncMock(return_value=({}, "standard", {})))
    import src.services.estimation_service as service
    from src.services.formwork_result import FormworkResult

    row = member(formwork_area_sfcgal=area)
    settings = SimpleNamespace(settings={}, quantity_basis="design", calculation_stale_at=None)
    db = AsyncMock()

    async def execute(sql, *args, **kwargs):
        query = str(sql)
        if "SELECT m.id, m.name" in query:
            return SimpleNamespace(fetchall=lambda: [row])
        if "SELECT o.member_id" in query:
            return SimpleNamespace(fetchall=lambda: [])
        if "AS plan_wkt" in query:  # 壁付きの梁の上面の読み（2026-11-28）。この形に壁付きの梁は無い
            return SimpleNamespace(fetchall=lambda: [])
        if "SELECT settings, quantity_basis" in query:
            return SimpleNamespace(fetchone=lambda: settings)
        return SimpleNamespace(scalar=lambda: True)

    db.execute.side_effect = execute
    monkeypatch.setattr(
        service.EstimationService,
        "_calc_column",
        # 積算式 A の代わり。2026-11-11 から呼び出しが案件の設定 column_through を名前つきで渡す
        lambda *a, **k: FormworkResult(
            member_id=str(row.id),
            member_name=row.name,
            member_type="COL",
            gross_area=4.0,
            deduction=0.0,
            net_area=4.0,
            concrete_volume=1.0,
            reasons=["synthetic formula"],
        ),
    )
    monkeypatch.setattr(service, "_apply_concrete_geometry", lambda *a: {})
    monkeypatch.setattr(service.OpeningProcessingService, "log_calculation_reason", AsyncMock())
    summary = AsyncMock(return_value={})
    monkeypatch.setattr(service, "build_summary", summary)
    result = await service.EstimationService.calculate_project(db, uuid4())
    detail = result["results"][0]
    if area == 0.0:
        assert detail["calculation_status"] == "calculated" and detail["adopted_area"] == 0.0
    else:
        assert detail["calculation_status"] == "excluded" and detail["has_error"]
        assert any("保存された面積が不正です" in reason for reason in detail["reasons"])
        assert result["completion"]["status"] == "partial"
        assert summary.call_args.kwargs["results"] == []


@pytest.fixture(autouse=True)
def _no_work_zone(monkeypatch):
    """偽の DB は現場の決めごとの表を読めないので、工区を分けない案件として流す（板 T-K0・工区の試験は test_work_zones）"""
    monkeypatch.setattr("src.services.work_zones.load_selection", AsyncMock(return_value=(None, None)))
