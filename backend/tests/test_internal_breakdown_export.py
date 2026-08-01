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


def _make_calc_result(by_classification=None, special_formwork=None, auxiliary_items=None, embedded_hardware=None):
    """estimation_service.calculate_project の戻り値を模擬"""
    return {
        "results": [],
        "summary": {
            "by_type": {},
            "by_classification": by_classification or [],
            "special_formwork": special_formwork or [],
            "auxiliary_items": auxiliary_items or [],
            "embedded_hardware": embedded_hardware or [],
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

    def _set(by_classification=None, special_formwork=None, auxiliary_items=None, embedded_hardware=None):
        async def fake_calc(db, project_id):
            return _make_calc_result(
                by_classification=by_classification,
                special_formwork=special_formwork,
                auxiliary_items=auxiliary_items,
                embedded_hardware=embedded_hardware,
            )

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

        # データ行 2 行(row 6-7) + 小計行(row 8) + 空行(row 9) + 総合計行(row 10)
        assert ws.cell(row=8, column=2).value == "型枠工事 小計"
        assert ws.cell(row=8, column=4).value == "=SUM(D6:D7)"
        assert ws.cell(row=8, column=7).value == "=SUM(G6:G7)"
        assert ws.cell(row=10, column=2).value == "合計"
        assert ws.cell(row=10, column=4).value == "=D8"
        assert ws.cell(row=10, column=7).value == "=G8"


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


# ============================================================
# ヘルパー: 全行スキャンでセル値を検索
# ============================================================


def _find_rows_with_value(ws, column: int, value: str) -> list[int]:
    """指定列に特定の値を含む行番号リストを返す"""
    result = []
    for row in range(1, ws.max_row + 1):
        cell_val = ws.cell(row=row, column=column).value
        if cell_val is not None and value in str(cell_val):
            result.append(row)
    return result


def _find_first_row_with_value(ws, column: int, value: str) -> int | None:
    """指定列に特定の値を含む最初の行番号を返す（見つからなければ None）"""
    rows = _find_rows_with_value(ws, column, value)
    return rows[0] if rows else None


# ============================================================
# 特殊型枠セクション（S1-C）
# ============================================================


class TestExportSpecialFormwork:
    """special_formwork セクションが正しく出力されることを検証"""

    SPECIAL_FORMWORK_DATA = [
        {"label": "溝型枠", "formwork_area": 15.5},
        {"label": "釜場型枠", "formwork_area": 8.2},
        {"label": "人通孔型枠", "formwork_area": 12.0},
    ]

    @pytest.mark.asyncio
    async def test_special_formwork_section_appears(self, mock_estimation):
        """summary に special_formwork があれば「特殊型枠」セクションが出力される"""
        mock_estimation(special_formwork=self.SPECIAL_FORMWORK_DATA)
        out = await InternalBreakdownExportService.export(db=None, project_id=uuid4(), project_name="test")
        wb = _load_xlsx(out)
        ws = wb["内訳書"]

        section_rows = _find_rows_with_value(ws, 2, "特殊型枠")
        # セクションヘッダーとして「特殊型枠」が存在（小計行とは別に）
        header_rows = [r for r in section_rows if ws.cell(row=r, column=2).value == "特殊型枠"]
        assert len(header_rows) >= 1, "「特殊型枠」セクションヘッダーが見つからない"

    @pytest.mark.asyncio
    async def test_special_formwork_items(self, mock_estimation):
        """各特殊型枠の名称と面積が正しい行に出力される"""
        mock_estimation(special_formwork=self.SPECIAL_FORMWORK_DATA)
        out = await InternalBreakdownExportService.export(db=None, project_id=uuid4(), project_name="test")
        wb = _load_xlsx(out)
        ws = wb["内訳書"]

        for item in self.SPECIAL_FORMWORK_DATA:
            label = item["label"]
            area = item["formwork_area"]
            item_row = _find_first_row_with_value(ws, 2, label)
            assert item_row is not None, f"「{label}」の行が見つからない"
            assert ws.cell(row=item_row, column=4).value == area, f"「{label}」の面積が不正: {ws.cell(row=item_row, column=4).value}"
            assert ws.cell(row=item_row, column=5).value == "m²", f"「{label}」の単位が不正"

    @pytest.mark.asyncio
    async def test_special_formwork_subtotal(self, mock_estimation):
        """小計行に SUM 数式がある"""
        mock_estimation(special_formwork=self.SPECIAL_FORMWORK_DATA)
        out = await InternalBreakdownExportService.export(db=None, project_id=uuid4(), project_name="test")
        wb = _load_xlsx(out)
        ws = wb["内訳書"]

        subtotal_row = _find_first_row_with_value(ws, 2, "特殊型枠 小計")
        assert subtotal_row is not None, "「特殊型枠 小計」行が見つからない"

        # 数量列（D）と金額列（G）に SUM 数式がある
        d_val = str(ws.cell(row=subtotal_row, column=4).value or "")
        g_val = str(ws.cell(row=subtotal_row, column=7).value or "")
        assert d_val.startswith("=SUM("), f"数量小計に SUM 数式がない: {d_val}"
        assert g_val.startswith("=SUM("), f"金額小計に SUM 数式がない: {g_val}"


# ============================================================
# 補助項目セクション（S1-D）
# ============================================================


class TestExportAuxiliaryItems:
    """auxiliary_items セクションが正しく出力されることを検証"""

    AUXILIARY_ITEMS_DATA = [
        {"name": "運搬費", "basis": "型枠面積比", "quantity": 100.0, "unit": "m²"},
        {"name": "躯体補修費", "basis": "型枠面積比", "quantity": 100.0, "unit": "m²"},
        {"name": "打継目地棒", "basis": "打継長さ", "quantity": 50.0, "unit": "m"},
        {"name": "誘発目地棒", "basis": "目地長さ", "quantity": 30.0, "unit": "m"},
        {"name": "止水板", "basis": "打継長さ", "quantity": 50.0, "unit": "m"},
    ]

    @pytest.mark.asyncio
    async def test_auxiliary_section_appears(self, mock_estimation):
        """summary に auxiliary_items があれば「補助項目」セクションが出力される"""
        mock_estimation(auxiliary_items=self.AUXILIARY_ITEMS_DATA)
        out = await InternalBreakdownExportService.export(db=None, project_id=uuid4(), project_name="test")
        wb = _load_xlsx(out)
        ws = wb["内訳書"]

        header_rows = _find_rows_with_value(ws, 2, "補助項目")
        # セクションヘッダーとして「補助項目」が存在（小計行とは別に）
        exact_header = [r for r in header_rows if ws.cell(row=r, column=2).value == "補助項目"]
        assert len(exact_header) >= 1, "「補助項目」セクションヘッダーが見つからない"

    @pytest.mark.asyncio
    async def test_auxiliary_items_content(self, mock_estimation):
        """5項目（運搬費/補修費/打継目地棒/誘発目地棒/止水板）が出力される"""
        mock_estimation(auxiliary_items=self.AUXILIARY_ITEMS_DATA)
        out = await InternalBreakdownExportService.export(db=None, project_id=uuid4(), project_name="test")
        wb = _load_xlsx(out)
        ws = wb["内訳書"]

        expected_names = ["運搬費", "躯体補修費", "打継目地棒", "誘発目地棒", "止水板"]
        for name in expected_names:
            item_row = _find_first_row_with_value(ws, 2, name)
            assert item_row is not None, f"「{name}」の行が見つからない"

        # 各項目の数量・単位も検証
        for item in self.AUXILIARY_ITEMS_DATA:
            item_row = _find_first_row_with_value(ws, 2, item["name"])
            assert ws.cell(row=item_row, column=4).value == item["quantity"], (
                f"「{item['name']}」の数量が不正: {ws.cell(row=item_row, column=4).value}"
            )
            assert ws.cell(row=item_row, column=5).value == item["unit"], (
                f"「{item['name']}」の単位が不正: {ws.cell(row=item_row, column=5).value}"
            )


# ============================================================
# 打込み金物手間セクション（S1-E）
# ============================================================


class TestExportEmbeddedHardware:
    """embedded_hardware セクションが正しく出力されることを検証"""

    HARDWARE_DATA = [
        {"type": "タラップ", "quantity": 3},
        {"type": "マンホール", "quantity": 2},
        {"type": "点検口", "quantity": 5},
    ]

    @pytest.mark.asyncio
    async def test_hardware_section_appears(self, mock_estimation):
        """summary に embedded_hardware（quantity > 0）があれば「打込み金物手間」セクションが出力される"""
        mock_estimation(embedded_hardware=self.HARDWARE_DATA)
        out = await InternalBreakdownExportService.export(db=None, project_id=uuid4(), project_name="test")
        wb = _load_xlsx(out)
        ws = wb["内訳書"]

        header_rows = _find_rows_with_value(ws, 2, "打込み金物手間")
        assert len(header_rows) >= 1, "「打込み金物手間」セクションヘッダーが見つからない"

        # 各アイテムも出力されている
        for item in self.HARDWARE_DATA:
            item_row = _find_first_row_with_value(ws, 2, item["type"])
            assert item_row is not None, f"「{item['type']}」の行が見つからない"
            assert ws.cell(row=item_row, column=4).value == item["quantity"], (
                f"「{item['type']}」の数量が不正"
            )
            assert ws.cell(row=item_row, column=5).value == "箇所", (
                f"「{item['type']}」の単位が「箇所」でない"
            )

    @pytest.mark.asyncio
    async def test_hardware_zero_quantity_skipped(self, mock_estimation):
        """quantity = 0 の項目はセクション自体が非表示"""
        zero_hardware = [
            {"type": "タラップ", "quantity": 0},
            {"type": "マンホール", "quantity": 0},
        ]
        mock_estimation(embedded_hardware=zero_hardware)
        out = await InternalBreakdownExportService.export(db=None, project_id=uuid4(), project_name="test")
        wb = _load_xlsx(out)
        ws = wb["内訳書"]

        header_rows = _find_rows_with_value(ws, 2, "打込み金物手間")
        assert len(header_rows) == 0, "quantity=0 のみの場合「打込み金物手間」セクションが表示されてはいけない"


# ============================================================
# 単価未設定の可視化（2026-08-01 段階1-5）
# ============================================================


class _FakeDB:
    """org_id の解決だけを担うダミー DB

    単価マスタ本体は UnitPriceService.get_price_map を差し替えて与えるため、
    ここは「organization_id が引ける」ことだけを満たせばよい。
    """

    def __init__(self, org_id):
        self._org_id = org_id

    async def execute(self, *args, **kwargs):
        org_id = self._org_id

        class _Result:
            def first(self):
                return (org_id,)

        return _Result()


@pytest.fixture
def mock_price_map(monkeypatch):
    """単価マスタ（item_key → 単価）を差し替え、それを引く db を返す fixture"""
    from src.services import unit_price_service as ups_module

    def _set(price_map: dict):
        async def fake_get_price_map(db, organization_id):
            return dict(price_map)

        monkeypatch.setattr(
            ups_module.UnitPriceService,
            "get_price_map",
            AsyncMock(side_effect=fake_get_price_map),
        )
        return _FakeDB(uuid4())

    return _set


CORE_TWO_ROWS = [
    {"formwork_type": "NORMAL", "location_type": "FOUNDATION", "label": "普通型枠 基礎部",
     "count": 1, "formwork_area": 100.0, "concrete_volume": 10.0},
    {"formwork_type": "NORMAL", "location_type": "ABOVE_GROUND", "label": "普通型枠 地上部",
     "count": 1, "formwork_area": 200.0, "concrete_volume": 20.0},
]


class TestExcelMissingUnitPrice:
    """単価マスタ未登録の行が「0 円で黙って合計に入る」状態を可視化する仕様を固定する

    金額の計算式（=IFERROR(D*F,0)）は変えない。未設定の行が
    冒頭サマリ・単価セルの塗り・備考・小計・合計のどこからでも見える、が仕様。
    """

    @pytest.mark.asyncio
    async def test_missing_cell_is_marked(self, mock_estimation):
        """単価未設定のセルは赤地で塗られ、備考（H列）に「単価未設定」が入る"""
        mock_estimation(CORE_TWO_ROWS)
        out = await InternalBreakdownExportService.export(
            db=None, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        for r in (6, 7):
            price_cell = ws.cell(row=r, column=6)
            assert price_cell.value is None, "未設定なのに単価が入っている"
            assert price_cell.fill.start_color.rgb == "00FFC7CE", (
                f"row {r} の単価セルが未設定色で塗られていない: {price_cell.fill.start_color.rgb}")
            assert ws.cell(row=r, column=8).value == "単価未設定"
            # 金額式は従来どおり（未設定でも式は変えない＝手入力すればすぐ効く）
            assert ws.cell(row=r, column=7).value == f"=IFERROR(D{r}*F{r},0)"

    @pytest.mark.asyncio
    async def test_header_summary_shows_missing_count(self, mock_estimation):
        """冒頭（3行目）に「単価未設定 N 件」のサマリが出る"""
        mock_estimation(CORE_TWO_ROWS)
        out = await InternalBreakdownExportService.export(
            db=None, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        summary = str(ws.cell(row=3, column=1).value or "")
        assert "単価未設定・0円 2 件" in summary, f"冒頭サマリが出ていない: {summary}"

    @pytest.mark.asyncio
    async def test_totals_carry_missing_count(self, mock_estimation):
        """全行未設定のとき、小計行と合計行の備考に「単価未設定 N 件」が併記される"""
        mock_estimation(CORE_TWO_ROWS)
        out = await InternalBreakdownExportService.export(
            db=None, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        subtotal_row = _find_first_row_with_value(ws, 2, "型枠工事 小計")
        assert "単価未設定・0円 2 件" in str(ws.cell(row=subtotal_row, column=8).value or "")

        total_row = _find_first_row_with_value(ws, 2, "合計")
        assert "単価未設定・0円 2 件" in str(ws.cell(row=total_row, column=8).value or ""), (
            "合計行に未設定件数が併記されていない（0 円のまま黙って合算されて見える）")

    @pytest.mark.asyncio
    async def test_all_sections_counted(self, mock_estimation):
        """特殊型枠・補助項目・金物手間の未設定行も合計件数に入る"""
        mock_estimation(
            CORE_TWO_ROWS,
            special_formwork=[{"type": "MIZ", "label": "溝型枠", "formwork_area": 2.0}],
            auxiliary_items=[{"name": "運搬費", "basis": "面積比", "quantity": 10.0, "unit": "m²"}],
            embedded_hardware=[{"type": "タラップ", "quantity": 3}],
        )
        out = await InternalBreakdownExportService.export(
            db=None, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        # コア2 + 特殊1 + 補助1 + 金物1 = 5 件
        assert "単価未設定・0円 5 件" in str(ws.cell(row=3, column=1).value or "")

    @pytest.mark.asyncio
    async def test_registered_price_removes_warning(self, mock_estimation, mock_price_map):
        """単価を登録した行は塗り・備考・件数から消える（全行登録なら警告そのものが消える）"""
        mock_estimation(CORE_TWO_ROWS)
        db = mock_price_map({
            "CORE:NORMAL:FOUNDATION": 6800.0,
            "CORE:NORMAL:ABOVE_GROUND": 5900.0,
        })
        out = await InternalBreakdownExportService.export(
            db=db, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        assert ws.cell(row=6, column=6).value == 6800.0
        assert ws.cell(row=7, column=6).value == 5900.0
        # 備考は空（openpyxl は空文字を None として保存する）
        assert not ws.cell(row=6, column=8).value
        assert ws.cell(row=3, column=1).value is None, "全行登録済みなのに冒頭サマリが出ている"
        total_row = _find_first_row_with_value(ws, 2, "合計")
        assert ws.cell(row=total_row, column=8).value is None

    @pytest.mark.asyncio
    async def test_partial_registration_reduces_count(self, mock_estimation, mock_price_map):
        """1 区分だけ登録すると未設定件数が 1 減る"""
        mock_estimation(CORE_TWO_ROWS)
        db = mock_price_map({"CORE:NORMAL:FOUNDATION": 6800.0})
        out = await InternalBreakdownExportService.export(
            db=db, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        assert ws.cell(row=6, column=6).value == 6800.0
        assert not ws.cell(row=6, column=8).value
        assert ws.cell(row=7, column=6).value is None
        assert ws.cell(row=7, column=8).value == "単価未設定"
        assert "単価未設定・0円 1 件" in str(ws.cell(row=3, column=1).value or "")


class TestZeroUnitPriceIsWarned:
    """単価 0 円が「登録済み」として警告から消えないこと

    なぜ要るか:
        判定が `price is None` だけだと、マスタに 0 が保存されている行は
        「登録済み」と扱われ、塗り・備考・冒頭サマリ・件数の全てから消える。
        金額 0 円の行が黙って小計・総合計に入る＝本機能が防ごうとしている
        「見えない取りこぼし」そのものが再発する。
        0 は実際に保存できる（admin.py の検証は `0 <= price <= 10_000_000`、
        管理画面の検証は `price < 0` を弾くだけ）ので、机上の話ではない。
    """

    @pytest.mark.asyncio
    async def test_zero_price_is_marked_and_counted(self, mock_estimation, mock_price_map):
        """0 円で登録された行も赤地＋備考＋件数に出る（未登録とはラベルを分ける）"""
        mock_estimation(CORE_TWO_ROWS)
        db = mock_price_map({"CORE:NORMAL:FOUNDATION": 0.0,
                             "CORE:NORMAL:ABOVE_GROUND": 6800.0})
        out = await InternalBreakdownExportService.export(
            db=db, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        assert ws.cell(row=6, column=6).value == 0.0
        assert ws.cell(row=6, column=8).value == "単価0円", "0円の行が無警告で通っている"
        assert ws.cell(row=6, column=6).fill.start_color.rgb.endswith("FFC7CE")
        # 単価が入っている行は警告しない（0円だけを識別できていることの確認）
        assert not ws.cell(row=7, column=8).value
        assert "単価未設定・0円 1 件" in str(ws.cell(row=3, column=1).value or "")

    @pytest.mark.asyncio
    async def test_rows_flag_zero_price(self, mock_estimation, mock_price_map):
        """画面側（rows）でも 0 円は未設定と同じ強さで印が立つ"""
        mock_estimation(CORE_TWO_ROWS)
        db = mock_price_map({"CORE:NORMAL:FOUNDATION": 0.0,
                             "CORE:NORMAL:ABOVE_GROUND": 6800.0})
        data = await InternalBreakdownExportService.rows(db=db, project_id=uuid4())

        core = next(s for s in data["sections"] if s["key"] == "core")
        assert core["rows"][0]["unit_price"] == 0.0
        assert core["rows"][0]["unit_price_missing"] is True
        assert core["rows"][0]["unit_price_note"] == "単価0円"
        assert core["rows"][1]["unit_price_missing"] is False
        assert core["rows"][1]["unit_price_note"] is None
        assert data["unit_price_missing_count"] == 1

    def test_price_issue_note_boundaries(self):
        """判定関数の境界（None / 0 / 負 / 正）を1か所で固定する"""
        from src.services.internal_breakdown_export_service import price_issue_note

        assert price_issue_note(None) == "単価未設定"
        assert price_issue_note(0) == "単価0円"
        assert price_issue_note(0.0) == "単価0円"
        assert price_issue_note(-1) == "単価0円"
        assert price_issue_note(0.01) is None
        assert price_issue_note(6800.0) is None


class TestRowsMissingUnitPrice:
    """rows API（内訳書プレビュー）が未設定行を明示すること"""

    @pytest.mark.asyncio
    async def test_rows_flag_missing_without_master(self, mock_estimation):
        """単価マスタが無いとき、全行に unit_price_missing=True が立つ"""
        mock_estimation(
            CORE_TWO_ROWS,
            special_formwork=[{"type": "MIZ", "label": "溝型枠", "formwork_area": 2.0}],
            auxiliary_items=[{"name": "運搬費", "basis": "面積比", "quantity": 10.0, "unit": "m²"}],
            embedded_hardware=[{"type": "タラップ", "quantity": 3}],
        )
        data = await InternalBreakdownExportService.rows(db=None, project_id=uuid4())

        all_rows = [r for s in data["sections"] for r in s["rows"]]
        assert all(r["unit_price_missing"] for r in all_rows)
        assert data["unit_price_missing_count"] == len(all_rows) == 5
        core = next(s for s in data["sections"] if s["key"] == "core")
        assert core["unit_price_missing_count"] == 2

    @pytest.mark.asyncio
    async def test_rows_flag_clears_for_registered_row(self, mock_estimation, mock_price_map):
        """単価を登録した行だけ unit_price_missing=False になり、件数も 1 減る"""
        mock_estimation(CORE_TWO_ROWS)
        db = mock_price_map({"CORE:NORMAL:FOUNDATION": 6800.0})
        data = await InternalBreakdownExportService.rows(db=db, project_id=uuid4())

        core = next(s for s in data["sections"] if s["key"] == "core")
        assert core["rows"][0]["unit_price"] == 6800.0
        assert core["rows"][0]["unit_price_missing"] is False
        assert core["rows"][1]["unit_price_missing"] is True
        assert data["unit_price_missing_count"] == 1
