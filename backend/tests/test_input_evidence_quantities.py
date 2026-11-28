"""Synthetic evidence uncertainty through quantity/read/estimate exits; no database."""

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from test_quantity_safety_gate import member

from src.services.calculation_service import CalculationService
from src.services.quantity_read_service import QuantityReadService
from src.services.quantity_validation import evidence_quantity_errors


@pytest.fixture(autouse=True)
def no_page_inventory(monkeypatch):
    async def passthrough(db, project_id, completion):
        return completion

    monkeypatch.setattr("src.services.drawing_coverage_review.apply_project_coverage", passthrough)


def ambiguous(**changes):
    return member(
        type="FND",
        name="SYNTHETIC-F2",
        width=1.6,
        depth=1.6,
        height=0.45,
        ai_extracted={"input_evidence": {"unresolved_fields": ["depth(平面もう一辺)"]}},
        **changes,
    )


@pytest.mark.parametrize("locked,frozen", [(False, False), (True, False), (False, True)])
async def test_unresolved_source_and_same_floor_dependencies_are_not_known_quantities(
    locked, frozen
):
    row = ambiguous(is_locked=locked, is_locked_by_approval=frozen)
    dependent = member(name="SAME-FLOOR", floor_id=row.floor_id)
    # 別の階の部材は壁にする（柱なら、基礎が未解決の時は柱の下端の決めのために待つ・test_evidence_dependents）
    other = member(name="OTHER-FLOOR", type="WAL", concrete_volume=0.001)
    db = AsyncMock()
    db.execute.return_value = SimpleNamespace(fetchall=lambda: [row, dependent, other])
    result = await CalculationService.calculate_project_formwork(db, uuid4(), save_history=False)
    assert result["completion"] == dict(
        status="partial", calculated_count=1, excluded_count=2, unconfirmed_count=1
    )
    assert result["total_formwork_area"] == 4
    assert result["total_concrete_volume"] == 0.001
    direct, indirect, valid = result["details"]
    assert direct["input_status"]["quantity_blocking"]
    assert "原図との対応根拠が未解決" in direct["calculation_errors"][0]
    assert "同じ階" in indirect["calculation_errors"][0]
    assert valid["calculation_status"] == "calculated"
    assert row.formwork_area == 4 and row.concrete_volume == 1
    db.commit.assert_not_called()


async def test_ordinary_unconfirmed_but_unambiguous_preview_keeps_its_quantity():
    row = member(ai_extracted={"input_evidence": {"unresolved_fields": []}})
    db = AsyncMock()
    db.execute.return_value = SimpleNamespace(fetchall=lambda: [row])
    result = await CalculationService.calculate_project_formwork(db, uuid4(), save_history=False)
    assert result["details"][0]["calculation_status"] == "calculated"
    assert result["completion"]["unconfirmed_count"] == 1
    assert result["completion"]["status"] == "partial"
    assert result["total_formwork_area"] == 4


@pytest.mark.parametrize("mode", ["standard", "net", "diff"])
async def test_net_mode_cannot_reintroduce_unresolved_geometry(mode, monkeypatch):
    row = ambiguous()
    db = AsyncMock()
    db.execute.return_value = SimpleNamespace(fetchall=lambda: [row])
    monkeypatch.setattr(
        "src.services.spatial_calculation_service_v2.SpatialCalculationServiceV2.compute_formwork_areas",
        AsyncMock(return_value={row.id: 999}),
    )
    result = await CalculationService.get_formwork_report(db, uuid4(), mode=mode)
    detail = (result["net"] if mode == "diff" else result)["details"][0]
    assert detail["calculation_status"] == "excluded"
    assert detail["formwork_area"] == 0
    assert result["completion"]["status"] == "partial"


async def test_bottom_formwork_is_unknown_for_unresolved_and_dependent_members():
    from src.services.bottom_formwork import bottom_formwork

    row = ambiguous()
    neighbor = member(floor_id=row.floor_id)
    # 別の階の部材は壁にする（柱なら、基礎が未解決の時は柱の下端の決めのために待つ・test_evidence_dependents）
    independent = member(type="WAL")
    rows = [row, neighbor, independent]
    saved = bottom_formwork("geometry_b", gross=2)
    db = AsyncMock()
    db.execute.side_effect = [
        SimpleNamespace(fetchall=lambda: rows),
        SimpleNamespace(
            fetchall=lambda: [
                SimpleNamespace(
                    member_id=r.id, calculation_type="formwork_b", bottom_formwork=saved
                )
                for r in rows
            ]
        ),
    ]
    result = await QuantityReadService.read_bottom_formwork(db, uuid4())
    assert result["summary"] == dict(
        known_area_m2=2, total_area_m2=None, unavailable_count=2, member_count=3
    )
    for item in result["rows"][:2]:
        assert item["bottom_formwork"]["net_area_m2"] is None
        assert item["bottom_formwork"]["reason_codes"] == ["INPUT_EVIDENCE_UNRESOLVED"]
    db.commit.assert_not_called()


@pytest.mark.parametrize("lock", ["none", "manual", "approval"])
async def test_estimation_skips_uncertain_floor_before_any_formula(lock, monkeypatch):
    # 最下階の柱の決め（2026-11-14）は DB の部材の置かれ方を読む。この試験の DB はまねなので、決め無しを返す
    monkeypatch.setattr("src.services.lowest_column_records.project_decisions",
                        AsyncMock(return_value=({}, "standard", {})))
    import src.services.estimation_service as service

    row = ambiguous(is_locked=lock == "manual", is_locked_by_approval=lock == "approval")
    neighbor = member(floor_id=row.floor_id)
    rows = [row, neighbor]
    db = AsyncMock()

    async def execute(sql, *args, **kwargs):
        query = str(sql)
        if "SELECT m.id, m.name" in query:
            return SimpleNamespace(fetchall=lambda: rows)
        if "SELECT o.member_id" in query:
            return SimpleNamespace(fetchall=lambda: [])
        if "AS plan_wkt" in query:  # 壁付きの梁の上面の読み（2026-11-28）。この形に壁付きの梁は無い
            return SimpleNamespace(fetchall=lambda: [])
        if "SELECT settings, quantity_basis" in query:
            return SimpleNamespace(
                fetchone=lambda: SimpleNamespace(
                    settings={}, quantity_basis="design", calculation_stale_at=None
                )
            )
        return SimpleNamespace(scalar=lambda: True)

    db.execute.side_effect = execute

    def forbidden(*args):
        raise AssertionError("Unresolved geometry must not reach formulas")

    monkeypatch.setattr(service.EstimationService, "_calc_foundation", forbidden)
    monkeypatch.setattr(service.EstimationService, "_calc_column", forbidden)
    monkeypatch.setattr(service, "_apply_concrete_geometry", forbidden)
    monkeypatch.setattr(service.OpeningProcessingService, "log_calculation_reason", AsyncMock())
    summary = AsyncMock(return_value={})
    monkeypatch.setattr(service, "build_summary", summary)
    result = await service.EstimationService.calculate_project(db, uuid4())
    assert result["completion"]["excluded_count"] == 2
    assert result["completion"]["status"] == "partial"
    assert all(r["calculation_status"] == "excluded" and r["has_error"] for r in result["results"])
    assert summary.call_args.kwargs["members"] == []
    updates = [
        str(c.args[0]) for c in db.execute.call_args_list if "UPDATE members SET" in str(c.args[0])
    ]
    assert updates and all(
        "concrete_volume = NULL" in sql and "is_locked_by_approval" in sql for sql in updates
    )
    assert row.formwork_area == 4 and row.concrete_volume == 1


async def test_quantity_exports_carry_exclusion_and_blank_cells(monkeypatch):
    from io import BytesIO

    from openpyxl import load_workbook

    from src.services.export_service import ExportService

    row = ambiguous()
    db = AsyncMock()
    db.execute.return_value = SimpleNamespace(fetchall=lambda: [row])
    result = await CalculationService.calculate_project_formwork(db, uuid4(), save_history=False)
    book = load_workbook(BytesIO(ExportService.export_excel(result).getvalue()), data_only=True)
    rows = list(book["Details"].values)
    headers, data = rows[0], rows[1]
    assert data[headers.index("formwork_area")] is None
    assert data[headers.index("concrete_volume")] is None
    text = " ".join(str(v) for s in book for cells in s.values for v in cells if v is not None)
    assert "未確定" in text and "原図との対応根拠が未解決" in text


def test_dependency_gate_is_explicit_and_not_based_on_provisional_distance():
    floor = uuid4()
    rows = [
        {"id": "a", "floor_id": floor},
        {"id": "b", "floor_id": floor},
        {"id": "c", "floor_id": uuid4()},
    ]
    statuses = {
        "a": {
            "quantity_blocking": True,
            "evidence_review": {"issues": [{"message": "axis unresolved", "resolved": False}]},
        },
        "b": {"quantity_blocking": False},
        "c": {"quantity_blocking": False},
    }
    assert set(evidence_quantity_errors(rows, statuses)) == {"a", "b"}


def test_bottom_sql_projects_all_evidence_fingerprint_inputs():
    from src.services.member_input_review import INPUT_FIELDS
    from src.services.quantity_read_service import _MEMBERS_SQL

    sql = str(_MEMBERS_SQL)
    for field in (*INPUT_FIELDS, "ai_extracted", "properties", "is_confirmed"):
        assert f"m.{field}" in sql, field
