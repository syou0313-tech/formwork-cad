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
    return member(**{
        "type": "FND",
        "name": "SYNTHETIC-F2",
        "width": 1.6,
        "depth": 1.6,
        "height": 0.45,
        "ai_extracted": {"input_evidence": {"unresolved_fields": ["depth(平面もう一辺)"]}},
        **changes,
    })


@pytest.mark.parametrize("locked,frozen", [(False, False), (True, False), (False, True)])
async def test_unresolved_source_and_same_floor_dependencies_are_provisional_quantities(
    locked, frozen
):
    # 分からない値は仮で進める（2026-11-29 板 T-X0 の (2)）: 保存された値があれば仮の値で合計に入れ、仮の印を付けて
    # 確定にしない。値の無い部材は今までどおり外す（下の C-NULL）
    row = ambiguous(is_locked=locked, is_locked_by_approval=frozen)
    dependent = member(name="SAME-FLOOR", floor_id=row.floor_id)
    unsaved = member(name="SAME-FLOOR-NULL", floor_id=row.floor_id, formwork_area=None,
                     formwork_area_sfcgal=None, concrete_volume=None)
    # 別の階の部材は壁にする（柱なら、基礎が未解決の時は柱の下端の決めのために待つ・test_evidence_dependents）
    other = member(name="OTHER-FLOOR", type="WAL", concrete_volume=0.001)
    db = AsyncMock()
    db.execute.return_value = SimpleNamespace(fetchall=lambda: [row, dependent, unsaved, other])
    result = await CalculationService.calculate_project_formwork(db, uuid4(), save_history=False)
    assert result["completion"] == dict(
        status="partial", calculated_count=3, excluded_count=1, unconfirmed_count=1, provisional_count=2
    )
    assert result["total_formwork_area"] == 12
    assert result["total_concrete_volume"] == 2.001
    direct, indirect, left, valid = result["details"]
    assert direct["input_status"]["quantity_blocking"]
    assert direct["calculation_status"] == indirect["calculation_status"] == "provisional"
    assert direct["formwork_area"] == indirect["formwork_area"] == 4
    assert direct["calculation_errors"] == indirect["calculation_errors"] == []
    assert "原図との対応根拠が未解決" in direct["provisional_reasons"][0]
    assert "同じ階" in indirect["provisional_reasons"][0]
    assert left["calculation_status"] == "excluded" and left["formwork_area"] == 0
    assert "同じ階" in left["calculation_errors"][0] and left["provisional_reasons"] == []
    assert valid["calculation_status"] == "calculated" and valid["provisional_reasons"] == []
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
async def test_net_mode_keeps_the_provisional_mark_and_cannot_reintroduce_unsaved_geometry(mode, monkeypatch):
    # 値のある未解決の部材は仮（純の値でも仮の印のまま）。値の無い部材は純の値で戻さない（2026-11-29 板 T-X0 の (2)）
    row = ambiguous()
    unsaved = ambiguous(name="SYNTHETIC-F3", floor_id=row.floor_id, formwork_area=None,
                        formwork_area_sfcgal=None, concrete_volume=None)
    db = AsyncMock()
    db.execute.return_value = SimpleNamespace(fetchall=lambda: [row, unsaved])
    monkeypatch.setattr(
        "src.services.spatial_calculation_service_v2.SpatialCalculationServiceV2.compute_formwork_areas",
        AsyncMock(return_value={row.id: 999, unsaved.id: 999}),
    )
    result = await CalculationService.get_formwork_report(db, uuid4(), mode=mode)
    report = result["net"] if mode == "diff" else result
    detail, left = report["details"]
    assert report["by_floor"][detail["floor_name"]]["concrete"] == report["total_concrete_volume"] == 1
    assert report["by_type"][detail["type"]]["concrete"] == 1
    assert detail["calculation_status"] == "provisional"
    assert detail["formwork_area"] == (4 if mode == "standard" else 999)
    assert left["calculation_status"] == "excluded"
    assert left["formwork_area"] == 0
    assert result["completion"]["status"] == "partial"
    assert result["completion"]["provisional_count"] == 1 and result["completion"]["excluded_count"] == 1


async def test_bottom_formwork_is_provisional_for_saved_and_unknown_for_unsaved_held_members():
    from src.services.bottom_formwork import bottom_formwork

    row = ambiguous()
    neighbor = member(floor_id=row.floor_id)
    unsaved = member(floor_id=row.floor_id, formwork_area=None, formwork_area_sfcgal=None, concrete_volume=None)
    # 別の階の部材は壁にする（柱なら、基礎が未解決の時は柱の下端の決めのために待つ・test_evidence_dependents）
    independent = member(type="WAL")
    rows = [row, neighbor, unsaved, independent]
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
    # 値のある未解決の部材と同じ階の部材は仮の値で出す（2026-11-29 板 T-X0 の (2)）。値の無い部材は今までどおり不明
    assert result["summary"] == dict(
        known_area_m2=6, total_area_m2=None, unavailable_count=1, member_count=4, provisional_count=2
    )
    for item in result["rows"][:2]:
        assert item["bottom_formwork"]["net_area_m2"] == 2 and item["provisional"]
        assert "INPUT_EVIDENCE_UNRESOLVED" not in item["bottom_formwork"]["reason_codes"]
    left, independent = result["rows"][2:]
    assert left["bottom_formwork"]["net_area_m2"] is None and not left["provisional"]
    assert left["bottom_formwork"]["reason_codes"] == ["INPUT_EVIDENCE_UNRESOLVED"]
    assert independent["bottom_formwork"]["net_area_m2"] == 2 and not independent["provisional"]
    db.commit.assert_not_called()


@pytest.mark.parametrize("lock", ["none", "manual", "approval"])
async def test_estimation_calculates_an_uncertain_floor_provisionally_but_never_a_member_without_a_value(
    lock, monkeypatch
):
    # 最下階の柱の決め（2026-11-14）は DB の部材の置かれ方を読む。この試験の DB はまねなので、決め無しを返す
    monkeypatch.setattr("src.services.lowest_column_records.project_decisions",
                        AsyncMock(return_value=({}, "standard", {})))
    import src.services.estimation_service as service

    from test_unplaced_position_gate import unplaced

    row = ambiguous(is_locked=lock == "manual", is_locked_by_approval=lock == "approval")
    neighbor = member(floor_id=row.floor_id)
    # 位置を読めないまま仮に置いた部材（値を持たない種類）は、式に届かせない（今までどおり外す）
    placeholder = unplaced()
    rows = [row, neighbor, placeholder]
    db = AsyncMock()

    async def execute(sql, *args, **kwargs):
        query = str(sql)
        if "SELECT m.id, m.name" in query:
            return SimpleNamespace(fetchall=lambda: rows)
        if "FROM operation_logs" in query:
            return SimpleNamespace(mappings=lambda: [])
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

    reached = []

    def guarded(original):
        def call(m, *args, **kwargs):
            if getattr(m, "name", None) == placeholder.name:
                raise AssertionError("A member without its own value must not reach formulas")
            reached.append(m.name)
            return original(m, *args, **kwargs)
        return call

    for name in ("_calc_foundation", "_calc_column", "_calc_generic"):
        monkeypatch.setattr(service.EstimationService, name, guarded(getattr(service.EstimationService, name)))
    monkeypatch.setattr(service, "_apply_concrete_geometry", guarded(service._apply_concrete_geometry))
    monkeypatch.setattr(service.OpeningProcessingService, "log_calculation_reason", AsyncMock())
    summary = AsyncMock(return_value={})
    monkeypatch.setattr(service, "build_summary", summary)
    result = await service.EstimationService.calculate_project(db, uuid4())
    assert result["completion"]["excluded_count"] == 1
    assert result["completion"]["provisional_count"] == 2
    assert result["completion"]["status"] == "partial"
    held, dependent, left = result["results"]
    assert held["calculation_status"] == dependent["calculation_status"] == "provisional"
    assert not held["has_error"] and not dependent["has_error"]
    assert left["calculation_status"] == "excluded" and left["has_error"]
    # 未解決の部材も同じ階の部材も、今の値で式を通した（仮の値）。固定・凍結した部材の採用は保存値のまま
    assert {"SYNTHETIC-F2", "SYNTHETIC"} <= set(reached)
    assert held["adopted_area"] == 4 if lock != "none" else held["adopted_area"] > 0
    assert summary.call_args.kwargs["members"] == [row, neighbor]
    updates = {
        str(c.args[1]["mid"]): str(c.args[0])
        for c in db.execute.call_args_list if "UPDATE members SET" in str(c.args[0])
    }
    assert all("is_locked_by_approval" in sql for sql in updates.values())
    assert "concrete_volume = NULL" in updates[str(placeholder.id)]
    for member_id in (row.id, neighbor.id):
        assert "needs_review = TRUE" in updates[str(member_id)] and "NULL" not in updates[str(member_id)]
    assert row.formwork_area == 4 and row.concrete_volume == 1


async def test_quantity_exports_mark_provisional_rows_and_blank_unsaved_cells(monkeypatch):
    from io import BytesIO

    from openpyxl import load_workbook

    from src.services.export_service import ExportService
    from src.services.quantity_validation import PROVISIONAL_NOTE

    row = ambiguous()
    unsaved = ambiguous(name="SYNTHETIC-F3", floor_id=row.floor_id, formwork_area=None,
                        formwork_area_sfcgal=None, concrete_volume=None)
    db = AsyncMock()
    db.execute.return_value = SimpleNamespace(fetchall=lambda: [row, unsaved])
    result = await CalculationService.calculate_project_formwork(db, uuid4(), save_history=False)
    book = load_workbook(BytesIO(ExportService.export_excel(result).getvalue()), data_only=True)
    rows = list(book["Details"].values)
    headers, held, left = rows[0], rows[1], rows[2]
    # 値のある未解決の部材は仮の値を刷る（2026-11-29 板 T-X0 の (2)）。値の無い部材は空欄のまま
    assert held[headers.index("formwork_area")] == 4
    assert held[headers.index("concrete_volume")] == 1
    assert left[headers.index("formwork_area")] is None
    assert left[headers.index("concrete_volume")] is None
    text = " ".join(str(v) for s in book for cells in s.values for v in cells if v is not None)
    assert "未確定" in text and "原図との対応根拠が未解決" in text
    assert PROVISIONAL_NOTE in text and "仮の数量を含む部材 1件" in text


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


@pytest.fixture(autouse=True)
def _no_work_zone(monkeypatch):
    """偽の DB は現場の決めごとの表を読めないので、工区を分けない案件として流す（板 T-K0・工区の試験は test_work_zones）"""
    monkeypatch.setattr("src.services.work_zones.load_selection", AsyncMock(return_value=(None, None)))
