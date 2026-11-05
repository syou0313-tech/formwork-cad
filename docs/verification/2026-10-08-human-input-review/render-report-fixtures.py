"""描画確認用。合成fixtureだけを製品exportへ渡し、実DBは利用しない。"""
import asyncio
import importlib.util
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import UUID

from src.services.export_service import ExportService
from src.services.internal_breakdown_export_service import InternalBreakdownExportService
from src.services.quantity_read_service import QuantityReadService


async def main():
    spec = importlib.util.spec_from_file_location("fixture", "/app/tests/test_report_preview_rendering.py")
    fixture = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fixture)
    out = Path("/evidence/report-previews")
    out.mkdir(exist_ok=True)
    data = fixture.preview_data()
    data["details"][1]["calculation_errors"] = [
        "原図の厚さを確認してください。断面図に記載がないため、追加資料と照合して厚さを入力してください。"
        "本行は未計算で、小計には含まれていません。"
    ]
    (out / "generic-partial.pdf").write_bytes(ExportService.export_pdf(data).getvalue())
    (out / "generic-partial.xlsx").write_bytes(ExportService.export_excel(data).getvalue())
    (out / "generic-partial.csv").write_text(ExportService.export_csv(data).getvalue(), encoding="utf-8")
    (out / "generic-partial.dxf").write_text(ExportService.export_dxf(data).getvalue(), encoding="utf-8")
    internal = fixture.internal_data()
    internal["results"][1]["calculation_errors"] = data["details"][1]["calculation_errors"]
    QuantityReadService.read_project_quantities = AsyncMock(return_value=internal)
    (out / "internal-partial.xlsx").write_bytes(await InternalBreakdownExportService.export(
        None, UUID("11111111-1111-1111-1111-111111111111"), "合成帳票の視認性確認"))
    print("Generated synthetic PDF / CSV / DXF / 2 XLSX; no DB calls.")


asyncio.run(main())
