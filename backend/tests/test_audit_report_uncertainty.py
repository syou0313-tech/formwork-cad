"""Pure audit export safety regression: no real DB, no quantity recalculation.

Standalone: pytest --noconftest -p no:cacheprovider tests/test_audit_report_uncertainty.py
"""

import asyncio
from copy import deepcopy
from types import SimpleNamespace
from uuid import UUID

import pytest

from src.services.audit_report_service import AREA_SOURCE_LABELS, AuditReportService
from src.services.quantity_read_service import QuantityReadService

PROJECT_ID = UUID("00000000-0000-0000-0000-000000000001")


class SyntheticResult:
    def __init__(self, rows=(), scalar=None):
        self.rows = list(rows)
        self.value = scalar

    def __iter__(self):
        return iter(self.rows)

    def first(self):
        return self.rows[0] if self.rows else None

    def scalar(self):
        return self.value


class SyntheticDB:
    """Only the four documented audit SELECTs are accepted; writes fail."""

    def __init__(self, status="approved", safety_factor=1.1):
        self.status = status
        self.safety_factor = safety_factor
        self.queries = []

    async def execute(self, statement, parameters=None):
        sql = str(statement)
        assert sql.lstrip().startswith("SELECT"), sql
        self.queries.append(sql)
        if "FROM calculation_reasons" in sql:
            return SyntheticResult(
                [
                    SimpleNamespace(
                        member_id="excluded",
                        reasoning="OLD_GEOMETRY_REFERENCE 98.76 m²",
                    )
                ]
            )
        if "p.settings AS settings" in sql:
            return SyntheticResult(
                [
                    SimpleNamespace(
                        settings={
                            "status": self.status,
                            "safety_factor": self.safety_factor,
                            "approved_by": "synthetic-reviewer",
                            "approved_at": "2026-11-09",
                        },
                        approver_email="reviewer@example.invalid",
                    )
                ]
            )
        if "FROM snapshots" in sql:
            return SyntheticResult()
        if "calculation_stale_at" in sql:
            return SyntheticResult()
        if "SELECT quantity_basis" in sql:
            return SyntheticResult(scalar="design")
        raise AssertionError(sql)


def valid_row(source="geometry_b", area=12.34):
    return {
        "member_id": "valid",
        "member_name": "VALID-C1",
        "member_type": "COL",
        "adopted_area": area,
        "area_source": source,
        "net_area": 8.0,
        "gross_area": 9.0,
        "deduction": 1.0,
        "has_error": False,
        "calculation_status": "calculated",
        "reasons": ["VALID_A_BASIS"],
    }


def excluded_row(**changes):
    return {
        **valid_row(),
        "member_id": "excluded",
        "member_name": "UNREVIEWED-C2",
        "adopted_area": 0,
        "concrete_volume": 0,
        "net_area": 87.65,
        "area_source": "excluded",
        "calculation_status": "excluded",
        "has_error": True,
        "calculation_errors": ["根拠未登録: 幅と原図の寸法を照合してください"],
        "input_status": {
            "quantity_blocking": True,
            "confirmation_required": True,
            "is_confirmed": False,
        },
        "reasons": ["OLD_A_REFERENCE 87.65 m²"],
        **changes,
    }


def quantity_data(rows, *, completion=None, status="approved"):
    return {
        "results": rows,
        "summary": {
            "total_formwork": 12.34,
            "total_concrete": 0.123,
            "by_classification": [{"label": "普通型枠", "formwork_area": 12.34, "count": 1}],
        },
        "completion": completion
        or {"status": "complete", "excluded_count": 0, "unconfirmed_count": 0},
        "report_status": status,
    }


def configure(monkeypatch, data):
    async def read(db, project_id):
        assert project_id == PROJECT_ID
        return deepcopy(data)

    monkeypatch.setattr(QuantityReadService, "read_project_quantities", read)


def build(monkeypatch, data, **db_options):
    configure(monkeypatch, data)
    return asyncio.run(
        AuditReportService.build_report_data(SyntheticDB(**db_options), PROJECT_ID, "合成監査帳票")
    )


def render(monkeypatch, data, **db_options):
    configure(monkeypatch, data)
    return asyncio.run(
        AuditReportService.export(SyntheticDB(**db_options), PROJECT_ID, "合成監査帳票")
    )


def pdf_text(pdf):
    import subprocess
    return subprocess.run(["pdftotext", "-layout", "-", "-"], input=pdf,
                          capture_output=True, check=True).stdout.decode("utf-8")


@pytest.mark.parametrize("adopted", [0, None, 98.76])
def test_excluded_quantity_is_unknown_not_zero_or_old_reference(monkeypatch, adopted):
    data = build(
        monkeypatch,
        quantity_data(
            [
                valid_row(),
                excluded_row(adopted_area=adopted),
            ]
        ),
    )
    row = data["members"][1]
    assert row["adopted_area"] is None
    assert row["area_source"] == "excluded"
    assert row["area_source_label"] == "未計算（小計対象外）"
    assert row["calculation_status"] == "excluded"
    assert row["reference_lines"] == []
    joined = " / ".join(row["basis_lines"])
    assert "根拠未登録" in joined
    assert "入力未確認" in joined
    assert "安全率" not in joined
    assert "OLD_" not in joined
    assert data["detail_total"] == data["cover_total"] == 12.34
    assert data["totals_match"] is True
    source = next(item for item in data["by_source"] if item["area_source"] == "excluded")
    assert source["area"] is None and source["count"] == 1
    assert data["report_notice"]["is_partial"] is True
    assert data["completion"]["excluded_count"] == 1


@pytest.mark.parametrize(
    "flag",
    [
        {"area_source": "excluded"},
        {"calculation_status": "excluded"},
        {"has_error": True},
        {"input_status": {"quantity_blocking": True}},
    ],
)
def test_each_exclusion_signal_prevents_fallback(monkeypatch, flag):
    row = {**valid_row(), **flag, "adopted_area": None}
    data = build(monkeypatch, quantity_data([row]))
    assert data["members"][0]["adopted_area"] is None
    assert data["members"][0]["area_source"] == "excluded"
    assert data["detail_total"] == 0
    assert data["report_notice"]["is_partial"] is True


def test_exclusion_legacy_error_reason_is_retained(monkeypatch):
    row = excluded_row(calculation_errors=[], reasons=["高さの根拠が不明です"])
    data = build(monkeypatch, quantity_data([row]))
    assert "高さの根拠が不明です" in data["members"][0]["basis_lines"]


@pytest.mark.parametrize("source", ["locked", "geometry_b", "estimation_a"])
def test_valid_quantities_keep_sources_rounding_and_factor(monkeypatch, source):
    data = build(monkeypatch, quantity_data([valid_row(source, 12.345)]))
    row = data["members"][0]
    assert row["adopted_area"] == 12.35
    assert row["area_source"] == source
    assert row["area_source_label"] == AREA_SOURCE_LABELS[source]
    assert any("安全率 1.1" in line for line in row["basis_lines"])
    assert data["report_notice"]["is_partial"] is False
    assert data["report_notice"]["is_draft"] is False


def test_partial_pdf_has_reason_and_subtotals_without_contract_claim(monkeypatch):
    text = pdf_text(render(monkeypatch, quantity_data([valid_row(), excluded_row()])))
    assert "未確定／計算済み小計" in text
    assert "未計算 1件" in text
    assert "型枠面積計算済み小計" in text
    assert "コンクリート体積計算済み小計: 0.123" in text
    assert "根拠未登録" in text
    assert "UNREVIEWED-C2 (COL)" in text
    assert "未計算（小計対象外）" in text
    assert "契約数量" not in text
    assert "OLD_" not in text
    assert "87.65" not in text and "98.76" not in text
    assert "UNREVIEWED-C2 (COL) — 0" not in text


def test_partial_page_coverage_alone_keeps_pdf_uncertain(monkeypatch):
    completion = {
        "status": "partial",
        "excluded_count": 0,
        "unconfirmed_count": 0,
        "drawing_coverage": {
            "pending_page_count": 2,
            "failed_page_count": 1,
            "excluded_page_count": 0,
            "issues": ["原図の未照合頁があります"],
        },
    }
    source = quantity_data([valid_row()], completion=completion)
    data = build(monkeypatch, source)
    assert data["completion"] == completion
    assert data["report_notice"]["is_partial"] is True
    text = pdf_text(render(monkeypatch, source))
    assert "計算済み小計" in text and "契約数量" not in text
    # PDFの折返し位置と空白は抽出器によって異なる。状態と頁数を比較する。
    unwrapped = "".join(text.split())
    assert "未確認2頁" in unwrapped and "処理失敗1頁" in unwrapped
    assert "原図の未照合頁があります" in unwrapped


@pytest.mark.parametrize("status, contract", [("approved", True), ("draft", False)])
def test_complete_pdf_contract_claim_requires_approval(monkeypatch, status, contract):
    text = pdf_text(render(monkeypatch, quantity_data([valid_row()], status=status), status=status))
    assert ("契約数量" in text) is contract
    assert "型枠面積合計（採用値）: 12.34" in text
    assert "コンクリート体積合計: 0.123" in text
    assert "計算済み小計" not in text


def test_report_reconciles_same_symbol_by_floor_and_id_and_keeps_assigned_partial_volumes(monkeypatch):
    first = "177a467b-e687-429c-bbc1-895d5f375840"
    second = "177a467b-e687-429c-bbc1-895d5f375841"
    rows = [
        {**valid_row(), "member_id": first, "floor_name": "1F", "concrete_volume": 1.35},
        {**valid_row(), "member_id": second, "floor_name": "2F", "concrete_volume": 0.250,
         "calculation_status": "provisional", "provisional_reasons": ["天端の照合待ち"]},
    ]
    report = "".join(pdf_text(render(monkeypatch, quantity_data(rows))).split())
    assert f"階:1F部材ID:{first}採用体積:1.350m³" in report
    assert f"階:2F部材ID:{second}採用体積:0.250m³（仮）" in report
    assert report.count("採用体積:") == 2


def test_report_does_not_confuse_excluded_missing_and_actual_zero_volumes(monkeypatch):
    text = "".join(pdf_text(render(monkeypatch, quantity_data([
        {**valid_row(), "member_id": "zero", "concrete_volume": 0},
        {**valid_row(), "member_id": "missing", "floor_name": "長" * 60},
        excluded_row(concrete_volume=123.456),
    ]))).split())
    assert "部材ID:zero採用体積:0.000m³" in text
    assert "部材ID:missing採用体積:記録なし" in text
    assert "部材ID:excluded採用体積:未計算（小計対象外）" in text
    assert "123.456" not in text
