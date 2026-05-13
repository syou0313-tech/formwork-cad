"""InternalBreakdownExportService の単体テスト（S1-F）

EstimationService.calculate_project を monkeypatch して、
DB アクセスなしで Excel 生成ロジック単体をテストする。
"""

import io
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from openpyxl import load_workbook

from src.services import internal_breakdown_export_service as ibe_module
from src.services.internal_breakdown_export_service import InternalBreakdownExportService


def _make_calc_result(by_classification=None):
    """estimation_service.calculate_project の戻り値を模擬"""
    return {
        "results": [],
        "summary": {
            "by_type": {},
            "by_classification": by_classification or [],
            "total_formwork": 0,
            "total_concrete": 0,
        },
        "mode": "estimation_standard",
        "standard": "公共建築数量積算基準（令和5年改定）",
    }


def _load_xlsx(binary: bytes):
    """バイナリ Excel を openpyxl で読む"""
    return load_workbook(io.BytesIO(binary), data_only=False)


@pytest.fixture
def mock_estimation(monkeypatch):
    """EstimationService.calculate_project を差し替える fixture"""

    def _set(by_classification):
        async def fake_calc(db, project_id):
            return _make_calc_result(by_classification=by_classification)

        monkeypatch.setattr(
            ibe_module.EstimationService,
            "calculate_project",
            AsyncMock(side_effect=fake_calc),
        )

    return _set


# ============================================================
# 基本構造
# ============================================================


class TestExportBasicStructure:
    """生成された Excel の基本構造"""

    @pytest.mark.asyncio
    async def test_export_returns_bytes(self, mock_estimation):
        mock_estimation([])
        out = await InternalBreakdownExportService.export(db=None, project_id=uuid4(), project_name="test")
        assert isinstance(out, bytes)
        assert len(out) > 0

    @pytest.mark.asyncio
    async def test_sheet_name_is_breakdown(self, mock_estimation):
        mock_estimation([])
        out = await InternalBreakdownExportService.export(db=None, project_id=uuid4(), project_name="test")
        wb = _load_xlsx(out)
        assert "内訳書" in wb.sheetnames

    @pytest.mark.asyncio
    async def test_title_row(self, mock_estimation):
        mock_estimation([])
        out = await InternalBreakdownExportService.export(db=None, project_id=uuid4(), project_name="UACJ-test")
        wb = _load_xlsx(out)
        ws = wb["内訳書"]
        assert ws.cell(row=1, column=1).value == "型枠工事 内訳書"

    @pytest.mark.asyncio
    async def test_project_name_appears(self, mock_estimation):
        mock_estimation([])
        out = await InternalBreakdownExportService.export(db=None, project_id=uuid4(), project_name="UACJ社有寮")
        wb = _load_xlsx(out)
        ws = wb["内訳書"]
        # row 2 に project 名が入っている
        assert "UACJ社有寮" in (ws.cell(row=2, column=1).value or "")

    @pytest.mark.asyncio
    async def test_headers_present(self, mock_estimation):
        mock_estimation([])
        out = await InternalBreakdownExportService.export(db=None, project_id=uuid4(), project_name="test")
        wb = _load_xlsx(out)
        ws = wb["内訳書"]
        # row 4 にヘッダー
        expected = ["記号", "名称", "品質・寸法", "数量", "単位", "単価", "金額", "備考"]
        for col_idx, expected_val in enumerate(expected, start=1):
            assert ws.cell(row=4, column=col_idx).value == expected_val


# ============================================================
# データ行
# ============================================================


class TestExportDataRows:
    """by_classification がデータ行に変換される"""

    @pytest.mark.asyncio
    async def test_single_classification_row(self, mock_estimation):
        mock_estimation([
            {
                "formwork_type": "NORMAL",
                "location_type": "FOUNDATION",
                "label": "普通型枠 基礎部",
                "count": 5,
                "formwork_area": 2775.0,
                "concrete_volume": 240.5,
            }
        ])
        out = await InternalBreakdownExportService.export(db=None, project_id=uuid4(), project_name="test")
        wb = _load_xlsx(out)
        ws = wb["内訳書"]

        # ヘッダー(4) + 大区分(5) + データ 1 行(6) + 合計(7) = 7 行構成
        # データ行は row=6
        assert ws.cell(row=6, column=2).value == "普通型枠"
        assert ws.cell(row=6, column=3).value == "基礎部"
        assert ws.cell(row=6, column=4).value == 2775.0
        assert ws.cell(row=6, column=5).value == "m²"
        # 金額は数式
        assert ws.cell(row=6, column=7).value == "=IFERROR(D6*F6,0)"

    @pytest.mark.asyncio
    async def test_six_classifications_all_present(self, mock_estimation):
        """6 区分すべてが行として出力される"""
        rows = []
        for ft in ["NORMAL", "EXPOSED"]:
            for lt, lt_label in [("FOUNDATION", "基礎部"), ("ABOVE_GROUND", "地上部"), ("EQUIPMENT_FOUNDATION", "設備基礎")]:
                rows.append({
                    "formwork_type": ft,
                    "location_type": lt,
                    "label": f"{'普通型枠' if ft == 'NORMAL' else '打放型枠'} {lt_label}",
                    "count": 1,
                    "formwork_area": 100.0,
                    "concrete_volume": 10.0,
                })

        mock_estimation(rows)
        out = await InternalBreakdownExportService.export(db=None, project_id=uuid4(), project_name="test")
        wb = _load_xlsx(out)
        ws = wb["内訳書"]

        # データ行 6 行・row=6 から row=11
        names_specs = []
        for r in range(6, 12):
            names_specs.append((ws.cell(row=r, column=2).value, ws.cell(row=r, column=3).value))

        assert ("普通型枠", "基礎部") in names_specs
        assert ("普通型枠", "地上部") in names_specs
        assert ("普通型枠", "設備基礎") in names_specs
        assert ("打放型枠", "基礎部") in names_specs
        assert ("打放型枠", "地上部") in names_specs
        assert ("打放型枠", "設備基礎") in names_specs

    @pytest.mark.asyncio
    async def test_total_row_has_sum_formula(self, mock_estimation):
        """合計行に SUM 数式が入っている"""
        mock_estimation([
            {"formwork_type": "NORMAL", "location_type": "FOUNDATION", "label": "普通型枠 基礎部",
             "count": 1, "formwork_area": 100.0, "concrete_volume": 10.0},
            {"formwork_type": "NORMAL", "location_type": "ABOVE_GROUND", "label": "普通型枠 地上部",
             "count": 1, "formwork_area": 200.0, "concrete_volume": 20.0},
        ])
        out = await InternalBreakdownExportService.export(db=None, project_id=uuid4(), project_name="test")
        wb = _load_xlsx(out)
        ws = wb["内訳書"]

        # データ行 2 行(row 6-7) + 空行(row 8) + 合計行(row 9)
        # S1-C/D/E 追加で総合計行の前に空行が入る
        assert ws.cell(row=9, column=2).value == "合計"
        assert ws.cell(row=9, column=4).value == "=SUM(D6:D7)"
        assert ws.cell(row=9, column=7).value == "=SUM(G6:G7)"


# ============================================================
# エッジケース
# ============================================================


class TestExportEdgeCases:
    """空・欠損データへの耐性"""

    @pytest.mark.asyncio
    async def test_empty_classification_does_not_crash(self, mock_estimation):
        """by_classification が空でも Excel 出力できる"""
        mock_estimation([])
        out = await InternalBreakdownExportService.export(db=None, project_id=uuid4(), project_name="test")
        assert len(out) > 0
        wb = _load_xlsx(out)
        ws = wb["内訳書"]
        # ヘッダー(4) + 大区分(5) + 空行(6) + 合計(7)
        # S1-C/D/E 追加で総合計行の前に空行が入る
        assert ws.cell(row=7, column=2).value == "合計"

    @pytest.mark.asyncio
    async def test_empty_project_name_uses_placeholder(self, mock_estimation):
        """project_name が空でも placeholder で出力できる"""
        mock_estimation([])
        out = await InternalBreakdownExportService.export(db=None, project_id=uuid4(), project_name="")
        wb = _load_xlsx(out)
        ws = wb["内訳書"]
        cell_val = ws.cell(row=2, column=1).value or ""
        assert "未指定" in cell_val
