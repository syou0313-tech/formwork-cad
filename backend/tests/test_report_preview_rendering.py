"""合成数量を帳票の最終バイトへ描画する。DB・API・外部通信は利用しない。"""
import copy
import io
import subprocess
from unittest.mock import AsyncMock
from uuid import uuid4

import ezdxf
import pandas as pd
import pytest
from openpyxl import load_workbook

from src.services.export_notice import report_notice
from src.services.export_service import ExportService
from src.services.internal_breakdown_export_service import InternalBreakdownExportService
from src.services.quantity_read_service import QuantityReadService


def preview_data():
    return {
        "total_formwork_area": 12.34,
        "total_concrete_volume": 1.234,
        "completion": {"status": "partial", "calculated_count": 1, "excluded_count": 1, "unconfirmed_count": 1},
        "report_status": "draft",
        "stale_warning": {"message": "fixture"},
        "details": [
            {"id": "normal", "name": "確認済み梁", "type": "GIR", "floor_name": "1F",
             "formwork_area": 12.34, "concrete_volume": 1.234,
             "width": 4, "depth": .3, "calculation_status": "calculated",
             "input_status": {"confirmation_required": True, "is_confirmed": True}},
            {"id": "missing", "name": "高さ未読の土間", "type": "DOM", "floor_name": "1F",
             "formwork_area": 0, "concrete_volume": 0, "geometry_wkt": "invalid",
             "calculation_status": "excluded", "missing_fields": ["height"],
             "calculation_errors": ["原図の厚さを確認してください"],
             "input_status": {"confirmation_required": True, "is_confirmed": False}},
        ],
    }


def internal_data():
    data = preview_data()
    data["results"] = [dict(row, member_name=row["name"], member_type=row["type"], member_id=row["id"])
                       for row in data["details"]]
    data["summary"] = {"total_formwork": 12.34, "total_concrete": 1.234,
                       "by_classification": [{"formwork_type": "NORMAL", "location_type": "FOUNDATION",
                                              "label": "普通型枠 基礎部", "count": 1,
                                              "formwork_area": 12.34, "concrete_volume": 1.234}]}
    return data


def assert_warning(text):
    assert "未確定" in text
    assert "計算済み小計" in text
    assert "未計算 1件／未確認 1件" in text
    assert "再計算待ち（保存値には更新途中の数量を含む場合があります）" in text


def pdf_text(data):
    return subprocess.run(["pdftotext", "-layout", "-", "-"], input=data,
                          capture_output=True, check=True, timeout=20).stdout.decode()


def test_notice_stale_even_when_warning_is_empty_dict():
    data = preview_data()
    data["stale_warning"] = {}
    assert "再計算待ち" in report_notice(data)["notice"]


def test_approved_complete_is_not_a_partial_total():
    data = preview_data()
    data.update(report_status="approved", stale_warning=None,
                completion={"status": "complete", "calculated_count": 2, "excluded_count": 0, "unconfirmed_count": 0})
    state = report_notice(data)
    assert state["label"] == "承認済み"
    assert state["quantity_label"] == "合計"
    assert not state["is_partial"]


def test_csv_notices_and_excluded_reason_without_zero_quantity():
    data = preview_data()
    original = copy.deepcopy(data)
    content = ExportService.export_csv(data).getvalue()
    assert_warning(content)
    rows = pd.read_csv(io.StringIO(content))
    assert rows.iloc[0].formwork_area == 12.34
    assert pd.isna(rows.iloc[1].formwork_area)
    assert "高さ・厚さ" in rows.iloc[1]["計算状態・理由"]
    assert data == original


def test_empty_csv_keeps_report_status():
    data = preview_data()
    data["details"] = []
    assert_warning(ExportService.export_csv(data).getvalue())


def test_generic_excel_keeps_total_and_reasons_in_file():
    book = load_workbook(ExportService.export_excel(preview_data()))
    summary = list(book["Summary"].values)
    assert summary[1] == ("Total Formwork Area（計算済み小計）", 12.34, "m2")
    assert summary[2] == ("Total Concrete Volume（計算済み小計）", 1.234, "m3")
    assert_warning(str(summary))
    rows = list(book["Details"].values)
    excluded = dict(zip(rows[0], rows[2]))
    assert excluded["formwork_area"] is None
    assert "原図の厚さを確認してください" in excluded["計算状態・理由"]


def test_pdf_body_and_each_page_keeps_notice():
    data = preview_data()
    data["details"] *= 30
    content = pdf_text(ExportService.export_pdf(data).getvalue())
    pages = [p for p in content.split("\f") if p.strip()]
    assert len(pages) > 1
    for page in pages:
        assert_warning(page)
    assert "型枠面積計算済み小計: 12.34" in content
    assert "原図の厚さを確認してください" in content
    assert "高さ・厚さ" in content


def test_dxf_notice_survives_invalid_excluded_geometry(tmp_path):
    path = tmp_path / "数量.dxf"
    path.write_bytes(ExportService.export_dxf(preview_data()).getvalue())
    doc = ezdxf.readfile(path)
    assert doc.encoding == "cp932"
    text = "\n".join(e.dxf.text for e in doc.modelspace().query("TEXT"))
    assert_warning(text)
    assert "12.34" in text
    assert "高さ未読の土間" in text
    assert "原図の厚さを確認してください" in text


@pytest.mark.parametrize("geometry", [None, "POLYGON ((3 -2, 7 -2, 7 0, 3 0, 3 -2))"])
def test_dxf_preserves_member_position_and_label(geometry, tmp_path):
    data = preview_data()
    data["details"][0].update(width=4, depth=2, pos_x=5, pos_y=-1, geometry_wkt=geometry)
    path = tmp_path / "図面.dxf"
    path.write_bytes(ExportService.export_dxf(data).getvalue())
    model = ezdxf.readfile(path).modelspace()
    outline, = model.query('POLYLINE[layer=="BEAM"]')
    assert outline.is_closed
    assert {(p.x, p.y) for p in outline.points()} == {
        (3000, -2000), (7000, -2000), (7000, 0), (3000, 0),
    }
    label, = [t for t in model.query("TEXT") if t.dxf.text == "確認済み梁"]
    assert tuple(label.dxf.align_point)[:2] == (5000, -900)


@pytest.mark.asyncio
async def test_internal_excel_and_rows_preserve_metadata_without_changing_formulas(monkeypatch):
    data = internal_data()
    fake = AsyncMock(return_value=data)
    monkeypatch.setattr(QuantityReadService, "read_project_quantities", fake)
    book = load_workbook(io.BytesIO(await InternalBreakdownExportService.export(None, uuid4(), "合成確認案件")))
    ws = book["内訳書"]
    assert_warning(ws["A3"].value)
    assert ws["A3"].alignment.wrap_text
    assert ws["D6"].value == 12.34
    assert ws["G6"].value == "=IFERROR(D6*F6,0)"
    assert ws["D7"].value == "=SUM(D6:D6)"
    assert ws["B9"].value == "計算済み小計"
    assert ws["D9"].value == "=D7"
    excluded = book["計算対象外"]
    assert excluded["A3"].value == "高さ未読の土間"
    assert "原図の厚さを確認してください" in excluded["D3"].value
    rows = await InternalBreakdownExportService.rows(None, uuid4())
    for key in ("completion", "stale_warning", "report_status"):
        assert rows[key] == data[key]
    assert rows["total_formwork"] == 12.34
    assert len(rows["excluded_members"]) == 1
    assert "原図の厚さを確認してください" in rows["excluded_members"][0]["exclusion_reason"]
