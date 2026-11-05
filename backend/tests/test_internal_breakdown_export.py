"""InternalBreakdownExportService の単体テスト（S1-F）

QuantityReadService.read_project_quantities を monkeypatch して、
DB アクセスなしで Excel 生成ロジック単体をテストする。
"""

import io
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from openpyxl import load_workbook

from src.services import internal_breakdown_export_service as ibe_module
from src.services.internal_breakdown_export_service import (
    SUMMARY_ROW,
    InternalBreakdownExportService,
)


def _make_calc_result(by_classification=None, special_formwork=None, auxiliary_items=None,
                      embedded_hardware=None, by_breakdown=None, total_formwork=0,
                      additional_items=None):
    """quantity_read_service.read_project_quantities の戻り値を模擬

    by_breakdown を渡さない呼び出しは「段階3-1 以前の形の summary」を模す。
    その場合の出力は段階3-1 以前とまったく同じ（階見出しも階小計も出ない）
    ＝互換経路の回帰にもなっている。
    """
    return {
        "results": [],
        "summary": {
            "by_type": {},
            "by_breakdown": by_breakdown or [],
            "by_classification": by_classification or [],
            "special_formwork": special_formwork or [],
            "auxiliary_items": auxiliary_items or [],
            "embedded_hardware": embedded_hardware or [],
            # 別途計上（2026-08-12 G-2）。渡さない呼び出しは追加前とまったく同じ出力
            "additional_items": additional_items or [],
            "total_formwork": total_formwork,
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
    """QuantityReadService.read_project_quantities を差し替える fixture

    2026-08-03 段階4-2 で内訳書の入力元が「計算実行」から
    「保存値の読み取り」へ変わったため、差し替え先も読み取り側へ移した。
    """

    def _set(by_classification=None, special_formwork=None, auxiliary_items=None,
             embedded_hardware=None, by_breakdown=None, total_formwork=0,
             additional_items=None):
        async def fake_calc(db, project_id):
            return _make_calc_result(
                by_classification=by_classification,
                special_formwork=special_formwork,
                auxiliary_items=auxiliary_items,
                embedded_hardware=embedded_hardware,
                by_breakdown=by_breakdown,
                total_formwork=total_formwork,
                additional_items=additional_items,
            )

        monkeypatch.setattr(
            ibe_module.QuantityReadService,
            "read_project_quantities",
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
        # タイトルには拾いの基準が併記される（2026-08-10 P0・行構成は従来のまま）。
        # db=None（このモック契約）では基準を取得できないため「基準未取得」と明示する
        assert str(ws.cell(row=1, column=1).value).startswith("型枠工事 内訳書")
        assert ws.cell(row=1, column=1).value == "型枠工事 内訳書【基準未取得】"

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
    """単価マスタ（item_key → 単価 / 労務比率）を差し替え、それを引く db を返す fixture

    labor_ratios を渡さない呼び出しは「単価は入れたが労務比率は未入力」の状態
    （2026-08-03 段階3-5 以前と同じ入力状況）を模す。
    その状態では労務費が出せないため、法定福利費は計上されない。

    productivities / labor_unit_price（2026-08-12 G-3）も同じ作法で、
    渡さない呼び出しは「歩掛を1つも入れていない」＝従来の労務比率だけの状態になる。
    ここを既定で空にしておくことで、歩掛を足しても既存テストの期待値は動かない。
    """
    from src.services import unit_price_service as ups_module

    def _set(price_map: dict, labor_ratios: dict | None = None,
             productivities: dict | None = None,
             labor_unit_price: float | None = None):
        async def fake_get_price_map(db, organization_id):
            return dict(price_map)

        async def fake_get_labor_ratio_map(db, organization_id):
            return dict(labor_ratios or {})

        async def fake_get_productivity_map(db, organization_id):
            return dict(productivities or {})

        async def fake_get_labor_unit_price(db, organization_id):
            return labor_unit_price

        monkeypatch.setattr(
            ups_module.UnitPriceService,
            "get_price_map",
            AsyncMock(side_effect=fake_get_price_map),
        )
        monkeypatch.setattr(
            ups_module.UnitPriceService,
            "get_labor_ratio_map",
            AsyncMock(side_effect=fake_get_labor_ratio_map),
        )
        monkeypatch.setattr(
            ups_module.UnitPriceService,
            "get_productivity_map",
            AsyncMock(side_effect=fake_get_productivity_map),
        )
        monkeypatch.setattr(
            ups_module.UnitPriceService,
            "get_labor_unit_price",
            AsyncMock(side_effect=fake_get_labor_unit_price),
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

        summary = str(ws.cell(row=SUMMARY_ROW, column=1).value or "")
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
        assert "単価未設定・0円 5 件" in str(ws.cell(row=SUMMARY_ROW, column=1).value or "")

    @pytest.mark.asyncio
    async def test_registered_price_removes_warning(self, mock_estimation, mock_price_map):
        """単価を登録した行は塗り・備考・件数から消える（全行登録なら警告そのものが消える）

        労務比率（2026-08-03 段階3-5）も入れる。「全部入っていれば警告ゼロ」の
        全部には労務比率も含まれるようになったため（単価だけ入れた状態は
        法定福利費が出せず、その旨の警告が正しく出る＝下の
        TestLegalWelfareIsLaborBased が固定している）。
        """
        mock_estimation(CORE_TWO_ROWS)
        db = mock_price_map({
            "CORE:NORMAL:FOUNDATION": 6800.0,
            "CORE:NORMAL:ABOVE_GROUND": 5900.0,
        }, {
            "CORE:NORMAL:FOUNDATION": 0.5,
            "CORE:NORMAL:ABOVE_GROUND": 0.5,
        })
        out = await InternalBreakdownExportService.export(
            db=db, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        assert ws.cell(row=6, column=6).value == 6800.0
        assert ws.cell(row=7, column=6).value == 5900.0
        # 備考は空（openpyxl は空文字を None として保存する）
        assert not ws.cell(row=6, column=8).value
        summary_text = ws.cell(row=SUMMARY_ROW, column=1).value
        assert "単価未設定" not in summary_text
        assert "未確定：未計算 0件／未確認 0件" in summary_text
        total_row = _find_first_row_with_value(ws, 2, "合計")
        assert ws.cell(row=total_row, column=8).value == "未確定（詳細は冒頭）"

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
        assert "単価未設定・0円 1 件" in str(ws.cell(row=SUMMARY_ROW, column=1).value or "")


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
        assert "単価未設定・0円 1 件" in str(ws.cell(row=SUMMARY_ROW, column=1).value or "")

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


# ============================================================
# 部位グループ × 階 × 型枠区分の粒度（2026-08-03 段階3-1）
# ============================================================
#
# 何を守るテスト群か:
#   内訳書は「普通型枠 地上部」1行では元請へ出せない（製品監査 critical 3）。
#   部位・階で行が割れること、そして **割っても総量が1 m² も動かないこと** を固定する。
#   総量が動いたらそれは粒度の話ではなく集計のバグ。

from src.services.breakdown_axes import (  # noqa: E402
    CORE_PRICE_AXES,
    ITEM_KEY_MAX_LEN,
    core_item_key,
    core_item_key_candidates,
    part_group_for,
    resolve_price,
)
from src.services.estimation_service import (  # noqa: E402
    build_breakdown_rows,
    rollup_classification,
)
from src.services.formwork_result import FormworkResult  # noqa: E402


class _FakeMemberRow:
    """members × floors の1行（build_breakdown_rows が読む属性だけ持つ）

    story_height は SQL の `f.story_height`（2026-08-03 段階3-2）に対応する。
    既定 None＝階高未入力で、実データの既定（列を足した直後の全案件）と同じ状態。
    """

    def __init__(self, member_id, mtype, floor_id, floor_name, elevation,
                 story_height=None):
        self.id = member_id
        self.type = mtype
        self.floor_id = floor_id
        self.floor_name = floor_name
        self.elevation = elevation
        self.story_height = story_height


def _fake_project(spec, story_height_by_floor=None):
    """(部材ID, 部材種別, 階ID, 階名, 標高, 採用面積, 型枠種別, 部位区分) から
    build_breakdown_rows の引数3点を組む

    story_height_by_floor: {階ID: 階高(m)}。渡さない階は階高未入力になる
    （段階3-2 の「推測しない」経路をそのまま踏む）
    """
    heights = story_height_by_floor or {}
    results, member_by_id, adopted = [], {}, {}
    for mid, mtype, fid, fname, elev, area, ft, lt in spec:
        r = FormworkResult(member_id=mid, member_name=mid, member_type=mtype,
                           gross_area=area, deduction=0, net_area=area,
                           concrete_volume=1.0, reasons=[])
        r.formwork_type = ft
        r.location_type = lt
        results.append(r)
        member_by_id[mid] = _FakeMemberRow(mid, mtype, fid, fname, elev,
                                           story_height=heights.get(fid))
        adopted[mid] = (area, 1.0, "estimation_a")
    return results, member_by_id, adopted


# 2階建て・柱/梁/壁/床 + 基礎（1F のみ）。採用値の合計は 1000.00 m²
TWO_FLOOR_SPEC = [
    ("m1", "COL", "f1", "1F", 0.0, 100.0, "NORMAL", "ABOVE_GROUND"),
    ("m2", "COL", "f1", "1F", 0.0, 50.0, "NORMAL", "ABOVE_GROUND"),
    ("m3", "GIR", "f1", "1F", 0.0, 120.0, "NORMAL", "ABOVE_GROUND"),
    ("m4", "BEM", "f1", "1F", 0.0, 30.0, "NORMAL", "ABOVE_GROUND"),
    ("m5", "FND", "f1", "1F", 0.0, 200.0, "NORMAL", "FOUNDATION"),
    ("m6", "COL", "f2", "2F", 3.5, 80.0, "NORMAL", "ABOVE_GROUND"),
    ("m7", "WAL", "f2", "2F", 3.5, 90.0, "EXPOSED", "ABOVE_GROUND"),
    ("m8", "SLB", "f2", "2F", 3.5, 330.0, "NORMAL", "ABOVE_GROUND"),
]
TWO_FLOOR_TOTAL = 1000.0


class TestBreakdownRowsSplit:
    """行が部位グループ × 階 × 型枠区分で割れる"""

    def test_rows_split_by_part_floor_and_classification(self):
        results, members, adopted = _fake_project(TWO_FLOOR_SPEC)
        rows = build_breakdown_rows(results, members, adopted)

        got = {(r["floor_name"], r["part_group"], r["formwork_type"], r["location_type"]):
               r["formwork_area"] for r in rows}
        assert got == {
            ("1F", "COLUMN", "NORMAL", "ABOVE_GROUND"): 150.0,   # m1+m2
            ("1F", "BEAM", "NORMAL", "ABOVE_GROUND"): 150.0,     # m3(大梁)+m4(小梁)
            ("1F", "FOUNDATION", "NORMAL", "FOUNDATION"): 200.0,
            ("2F", "COLUMN", "NORMAL", "ABOVE_GROUND"): 80.0,
            ("2F", "WALL", "EXPOSED", "ABOVE_GROUND"): 90.0,
            ("2F", "SLAB", "NORMAL", "ABOVE_GROUND"): 330.0,
        }, "部位・階・型枠区分のいずれかで行が割れていない"

    def test_large_and_small_beams_are_one_part_group(self):
        """大梁(GIR)と小梁(BEM)だけは1つの「梁」にまとめる（唯一まとめている組）"""
        assert part_group_for("GIR") == part_group_for("BEM") == "BEAM"

    def test_parapet_is_not_merged_into_wall(self):
        """パラペット・手摺壁・擁壁を「壁」に混ぜない

        混ぜると行の見出しは「壁」なのに中身にパラペットが入り、
        壁の単価がパラペットの数量へ掛かる（＝推測で金額が動く）。
        元請に出す内訳書としてもパラペットの数量が見えなくなる。
        """
        assert part_group_for("PAR") != part_group_for("WAL")
        assert part_group_for("HRW") != part_group_for("WAL")
        assert part_group_for("RWL") != part_group_for("WAL")

    def test_unknown_member_type_keeps_its_identity(self):
        """未知の部材型をまとめて「その他」にしない（別物が1行に合算されない）"""
        assert part_group_for("ZZZ") != part_group_for("YYY")
        assert part_group_for("ZZZ").endswith("ZZZ")

    def test_rows_are_ordered_by_floor_then_part(self):
        """並びは 階（標高順）→ 部位（施工順）。人が元請の内訳書と突き合わせる順"""
        results, members, adopted = _fake_project(TWO_FLOOR_SPEC)
        rows = build_breakdown_rows(results, members, adopted)

        assert [r["floor_name"] for r in rows] == ["1F"] * 3 + ["2F"] * 3
        # 1F は 基礎 → 柱 → 梁（PART_GROUP_ORDER の順）
        assert [r["part_group"] for r in rows[:3]] == ["FOUNDATION", "COLUMN", "BEAM"]

    def test_special_types_are_excluded_from_core(self):
        """特殊型枠7種はコア型枠に入らない（「特殊型枠」セクションで別掲するため）"""
        spec = TWO_FLOOR_SPEC + [
            ("mz", "MIZ", "f1", "1F", 0.0, 5.0, "NORMAL", "ABOVE_GROUND"),
        ]
        results, members, adopted = _fake_project(spec)
        rows = build_breakdown_rows(results, members, adopted, excluded_types=("MIZ",))

        assert all("mz" not in r["member_ids"] for r in rows)
        assert round(sum(r["formwork_area"] for r in rows), 2) == TWO_FLOOR_TOTAL


# 単価に効く軸ごとの「1点だけ違う2部材」。
# 基準は 柱・普通型枠・地上部・階高3.0m（＝区分 H3500）。
# 各軸はその1点だけを変える（他は基準と同じ）ので、行が割れなければ
# **その軸で行が割れていない**ことだけが原因になる。
#
# ⚠ CORE_PRICE_AXES に軸を足したらここにも足すこと。足し忘れると
#   test_every_price_axis_has_a_split_case が落ちて教える（黙って未検査にならない）。
_AXIS_VARIANTS: dict[str, tuple[dict, dict]] = {
    # (基準からの差分, もう一方の差分)
    "formwork_type": ({"ft": "NORMAL"}, {"ft": "EXPOSED"}),
    "location_type": ({"lt": "ABOVE_GROUND"}, {"lt": "FOUNDATION"}),
    "part_group": ({"mtype": "COL"}, {"mtype": "WAL"}),
    # 同じ階に階高の違う部材を置く（吹抜け・スキップフロアの形）。
    # floor_id が違えば元から行は割れるので、それでは階高区分の軸を検査できない
    "support_height_band": ({"story_height": 3.0}, {"story_height": 5.0}),
}


def _member_pair(diff: dict):
    """基準 + diff の部材1件（build_breakdown_rows の引数3点に足せる形）"""
    base = {"mtype": "COL", "ft": "NORMAL", "lt": "ABOVE_GROUND", "story_height": 3.0}
    return {**base, **diff}


class TestPriceAxesAlwaysSplitRows:
    """**単価に効く軸は必ず行を割る**（段階3 の中心的な構造不変条件）

    なぜ守るか（breakdown_axes.py の CORE_PRICE_AXES 直上のコメントが名指ししている事故）:
        行の item_key は `build_breakdown_rows` が **その行の軸**から作る。
        単価に効く軸が行を割らないと、別の単価が当たるべき部材が1行に合算され、
        **先に来た方の単価が全数量に掛かる**。数量の合計は保たれるので
        test_row_quantities_sum_to_total も test_every_member_appears_exactly_once も
        緑のまま通り、**金額だけが黙って変わる**。

    2026-08-03 の段階3検証で、BREAKDOWN_ROW_AXES から location_type や
    support_height_band を外しても全テストが緑だった（＝この不変条件は
    コメントだけで守られていた）。ここで構造と振る舞いの両方を固定する。
    """

    def test_price_axes_are_a_subset_of_row_axes(self):
        """構造: 単価キーの軸 ⊆ 行を割る軸"""
        from src.services.breakdown_axes import BREAKDOWN_ROW_AXES, CORE_PRICE_AXES

        leaked = sorted(set(CORE_PRICE_AXES) - set(BREAKDOWN_ROW_AXES))
        assert not leaked, (
            "単価に効くのに行を割らない軸があります"
            f"（別の単価の部材が1行に混ざり、先に来た方の単価が全部に掛かります）: {leaked}")

    def test_every_price_axis_has_a_split_case(self):
        """上の構造テストだけで満足しないための見張り（軸を足したら振る舞いも検査する）"""
        from src.services.breakdown_axes import CORE_PRICE_AXES

        untested = sorted(set(CORE_PRICE_AXES) - set(_AXIS_VARIANTS))
        assert not untested, (
            f"_AXIS_VARIANTS に無い単価軸があります（行が割れるか誰も見ていません）: {untested}")

    @pytest.mark.parametrize("axis", sorted(_AXIS_VARIANTS))
    def test_axis_splits_rows_and_keeps_the_total(self, axis):
        """振る舞い: その軸だけ違う2部材は、同じ階でも別の行・別の単価キーになる"""
        a, b = _AXIS_VARIANTS[axis]
        results, member_by_id, adopted = [], {}, {}
        for mid, diff in (("ma", a), ("mb", b)):
            spec = _member_pair(diff)
            r = FormworkResult(member_id=mid, member_name=mid,
                               member_type=spec["mtype"], gross_area=100.0,
                               deduction=0, net_area=100.0, concrete_volume=1.0,
                               reasons=[])
            r.formwork_type = spec["ft"]
            r.location_type = spec["lt"]
            results.append(r)
            # 階は同一（f1）。階が違えば元から割れてしまい、軸の検査にならない
            member_by_id[mid] = _FakeMemberRow(mid, spec["mtype"], "f1", "1F", 0.0,
                                               story_height=spec["story_height"])
            adopted[mid] = (100.0, 1.0, "estimation_a")

        rows = build_breakdown_rows(results, member_by_id, adopted)

        assert len(rows) == 2, (
            f"軸 {axis} が行を割っていません（別の単価の部材が1行に合算され、"
            f"先に来た方の単価が 200.0 m² 全部に掛かります）: {rows}")
        assert len({r["item_key"] for r in rows}) == 2, (
            f"軸 {axis} で行は割れましたが単価キーが同じです: "
            f"{[r['item_key'] for r in rows]}")
        # 割れても総量は動かない（段階3 の大前提）
        assert round(sum(r["formwork_area"] for r in rows), 2) == 200.0


class TestQuantityIsPreserved:
    """割っても総量が保たれる（この段階の中心的な不変条件）"""

    def test_row_quantities_sum_to_total(self):
        """全行の数量合計 == 採用値の総量

        軸を足す側（段階3-2 の階高区分など）が最初に壊すのがこの条件。
        1行が複数行に割れるだけ、が守られている限りここは緑のままになる。
        """
        results, members, adopted = _fake_project(TWO_FLOOR_SPEC)
        rows = build_breakdown_rows(results, members, adopted)

        assert round(sum(r["formwork_area"] for r in rows), 2) == TWO_FLOOR_TOTAL
        assert round(sum(a[0] for a in adopted.values()), 2) == TWO_FLOOR_TOTAL

    def test_every_member_appears_exactly_once(self):
        """各行の member_ids の和集合が全部材と一致し、重複が無い

        重複すれば総量が過大になり、漏れれば過小になる。
        合計の一致だけでは「+50 の重複と -50 の漏れ」が相殺されて素通りするため、
        集合そのものを突き合わせる。
        """
        results, members, adopted = _fake_project(TWO_FLOOR_SPEC)
        rows = build_breakdown_rows(results, members, adopted)

        listed = [mid for r in rows for mid in r["member_ids"]]
        assert len(listed) == len(set(listed)), "同じ部材が複数の行に入っている（総量が過大になる）"
        assert set(listed) == set(members), "行に現れない部材がある（総量が過小になる）"
        assert sum(r["count"] for r in rows) == len(members)

    def test_classification_is_rollup_of_rows(self):
        """by_classification は行を畳んだもの＝合計も部材も一致する"""
        results, members, adopted = _fake_project(TWO_FLOOR_SPEC)
        rows = build_breakdown_rows(results, members, adopted)
        classification = rollup_classification(rows)

        assert round(sum(c["formwork_area"] for c in classification), 2) == TWO_FLOOR_TOTAL
        assert sum(c["count"] for c in classification) == len(members)
        rolled = {mid for c in classification for mid in c["member_ids"]}
        assert rolled == set(members)
        # 6区分に畳まれている（今回の spec は 普通×地上 / 普通×基礎 / 打放×地上 の3区分）
        assert {(c["formwork_type"], c["location_type"]) for c in classification} == {
            ("NORMAL", "ABOVE_GROUND"), ("NORMAL", "FOUNDATION"), ("EXPOSED", "ABOVE_GROUND"),
        }

    @pytest.mark.asyncio
    async def test_preview_rows_sum_to_total_formwork(self, mock_estimation):
        """画面プレビュー（rows API）の全行合計が summary の total_formwork と一致

        total_formwork はコア型枠＋特殊型枠。補助項目・金物手間は単位が違うので入らない
        （Excel の D 列総合計と同じ定義）。
        """
        results, members, adopted = _fake_project(TWO_FLOOR_SPEC)
        breakdown = build_breakdown_rows(results, members, adopted)
        mock_estimation(
            by_breakdown=breakdown,
            by_classification=rollup_classification(breakdown),
            special_formwork=[{"type": "MIZ", "label": "溝型枠", "count": 1,
                               "formwork_area": 5.0, "member_ids": ["mz"]}],
            auxiliary_items=[{"name": "運搬費", "basis": "面積比", "quantity": 10.0, "unit": "m²"}],
            total_formwork=TWO_FLOOR_TOTAL + 5.0,
        )
        data = await InternalBreakdownExportService.rows(db=None, project_id=uuid4())

        area_rows = [r for s in data["sections"] if s["key"] in ("core", "special")
                     for r in s["rows"]]
        assert round(sum(r["quantity"] for r in area_rows), 2) == data["total_formwork"]


class TestExcelFloorLayout:
    """Excel が階ごとにまとまり、小計が二重計上にならない"""

    def _export(self, mock_estimation, **kwargs):
        results, members, adopted = _fake_project(TWO_FLOOR_SPEC)
        breakdown = build_breakdown_rows(results, members, adopted)
        mock_estimation(by_breakdown=breakdown,
                        by_classification=rollup_classification(breakdown),
                        total_formwork=TWO_FLOOR_TOTAL, **kwargs)
        return breakdown

    @pytest.mark.asyncio
    async def test_floor_headers_and_subtotals_appear(self, mock_estimation):
        self._export(mock_estimation)
        out = await InternalBreakdownExportService.export(
            db=None, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        assert _find_first_row_with_value(ws, 2, "1F 小計") is not None, "1F の階小計が無い"
        assert _find_first_row_with_value(ws, 2, "2F 小計") is not None, "2F の階小計が無い"
        # 階の見出し行（小計行と別に、B列がちょうど "1F" の行がある）
        assert [r for r in range(1, ws.max_row + 1)
                if ws.cell(row=r, column=2).value == "1F"], "1F の見出し行が無い"

    @pytest.mark.asyncio
    async def test_data_rows_carry_part_and_classification(self, mock_estimation):
        """データ行は 名称=部位 / 品質・寸法=型枠区分 / 記号=階"""
        self._export(mock_estimation)
        out = await InternalBreakdownExportService.export(
            db=None, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        col_row = _find_first_row_with_value(ws, 2, "柱")
        assert col_row is not None, "「柱」の行が無い"
        assert ws.cell(row=col_row, column=1).value == "1F"
        assert ws.cell(row=col_row, column=3).value == "普通型枠 地上部"
        assert ws.cell(row=col_row, column=4).value == 150.0

    @pytest.mark.asyncio
    async def test_section_subtotal_sums_floor_subtotals_only(self, mock_estimation):
        """工事小計は階小計だけを足す（データ行と階小計を両方足すと総量が倍になる）"""
        self._export(mock_estimation)
        out = await InternalBreakdownExportService.export(
            db=None, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        f1 = _find_first_row_with_value(ws, 2, "1F 小計")
        f2 = _find_first_row_with_value(ws, 2, "2F 小計")
        sub = _find_first_row_with_value(ws, 2, "型枠工事 小計")
        assert ws.cell(row=sub, column=4).value == f"=D{f1}+D{f2}"
        assert ws.cell(row=sub, column=7).value == f"=G{f1}+G{f2}"

    @pytest.mark.asyncio
    async def test_excel_quantities_sum_to_total(self, mock_estimation):
        """Excel のデータ行（階小計・工事小計を除く）の数量合計が総量と一致

        数式の評価はしない（openpyxl は計算しない）。数値が入っているセルだけを
        拾って足すことで、「行が増えた／消えた」を数量の側から検出する。
        """
        self._export(mock_estimation)
        out = await InternalBreakdownExportService.export(
            db=None, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        # 記号列（A）に階名が入っている行＝コア型枠のデータ行
        data_total = sum(
            ws.cell(row=r, column=4).value or 0
            for r in range(1, ws.max_row + 1)
            if ws.cell(row=r, column=1).value in ("1F", "2F")
        )
        assert round(data_total, 2) == TWO_FLOOR_TOTAL


class TestUnitPriceKeyAxes:
    """単価キーの軸（旧キーが引き続き効く／軸を足せる形になっている）"""

    def test_new_key_has_part_group(self):
        axes = {"formwork_type": "NORMAL", "location_type": "ABOVE_GROUND",
                "part_group": "COLUMN"}
        assert core_item_key(axes) == "CORE:NORMAL:ABOVE_GROUND:COLUMN"

    def test_candidates_fall_back_to_legacy_key(self):
        """候補の末尾は必ず旧キー CORE:{型枠種別}:{部位区分}"""
        axes = {"formwork_type": "NORMAL", "location_type": "ABOVE_GROUND",
                "part_group": "COLUMN"}
        assert core_item_key_candidates(axes) == [
            "CORE:NORMAL:ABOVE_GROUND:COLUMN",
            "CORE:NORMAL:ABOVE_GROUND",
        ]

    def test_legacy_price_is_used_when_part_price_missing(self):
        """旧 item_key で登録済みの単価が新キーの行でも引き当たる

        これが崩れると、段階3-1 を入れた瞬間に登録済みの単価が全部
        「単価未設定」に化けて金額 0 円になる。
        """
        axes = {"formwork_type": "NORMAL", "location_type": "ABOVE_GROUND",
                "part_group": "COLUMN"}
        price, matched = resolve_price(
            {"CORE:NORMAL:ABOVE_GROUND": 6800.0}, core_item_key_candidates(axes))
        assert price == 6800.0
        assert matched == "CORE:NORMAL:ABOVE_GROUND"

    def test_part_price_wins_over_legacy(self):
        """部位別を登録したらそちらが優先される（登録した意味が出る）"""
        axes = {"formwork_type": "NORMAL", "location_type": "ABOVE_GROUND",
                "part_group": "COLUMN"}
        price, matched = resolve_price(
            {"CORE:NORMAL:ABOVE_GROUND": 6800.0,
             "CORE:NORMAL:ABOVE_GROUND:COLUMN": 7200.0},
            core_item_key_candidates(axes))
        assert price == 7200.0
        assert matched == "CORE:NORMAL:ABOVE_GROUND:COLUMN"

    def test_support_height_band_is_the_last_price_axis(self):
        """支保工の階高区分が単価キーの **末尾** にあり、旧キーへ落ちる（段階3-2）

        末尾でないと、階高区分を1つ落としたキーが「部位グループを落としたキー」と
        同じ形になり、別の意味のキーが衝突する（＝別の区分の単価が当たる）。
        """
        axes = {"formwork_type": "NORMAL", "location_type": "ABOVE_GROUND",
                "part_group": "SLAB", "support_height_band": "H3500"}

        assert CORE_PRICE_AXES[-1] == "support_height_band"
        assert core_item_key(axes) == "CORE:NORMAL:ABOVE_GROUND:SLAB:H3500"
        assert core_item_key_candidates(axes) == [
            "CORE:NORMAL:ABOVE_GROUND:SLAB:H3500",
            "CORE:NORMAL:ABOVE_GROUND:SLAB",
            "CORE:NORMAL:ABOVE_GROUND",
        ]

    def test_axis_can_be_appended_without_breaking_legacy(self):
        """軸を末尾に足しても、旧キーへのフォールバックが残る

        段階3-5（労務費）がこの形に乗る。軸名を CORE_PRICE_AXES の末尾に足すだけで
        候補列が伸び、末尾は常に旧キーのままであることを固定する。
        （ここで使う "labor_type" はまだ実装されていない仮の軸。実装済みの軸を
         使うと二重に連結されて、この仕組みそのものを検査できない）
        """
        from src.services import breakdown_axes as ax

        axes = {"formwork_type": "NORMAL", "location_type": "ABOVE_GROUND",
                "part_group": "SLAB", "support_height_band": "H3500",
                "labor_type": "SKILLED"}
        candidates = ax.item_key_candidates(
            ax.CORE_KEY_PREFIX, axes,
            (*CORE_PRICE_AXES, "labor_type"), ax.CORE_PRICE_AXES_MIN)

        assert candidates == [
            "CORE:NORMAL:ABOVE_GROUND:SLAB:H3500:SKILLED",
            "CORE:NORMAL:ABOVE_GROUND:SLAB:H3500",
            "CORE:NORMAL:ABOVE_GROUND:SLAB",
            "CORE:NORMAL:ABOVE_GROUND",
        ]
        assert all(len(k) <= ITEM_KEY_MAX_LEN for k in candidates)

    @pytest.mark.asyncio
    async def test_preview_marks_fallback_to_legacy_price(self, mock_estimation, mock_price_map):
        """旧キーの単価に落ちた行は、画面でそれと分かる（黙って一般単価を使わない）"""
        results, members, adopted = _fake_project(TWO_FLOOR_SPEC)
        breakdown = build_breakdown_rows(results, members, adopted)
        mock_estimation(by_breakdown=breakdown,
                        by_classification=rollup_classification(breakdown),
                        total_formwork=TWO_FLOOR_TOTAL)
        db = mock_price_map({
            "CORE:NORMAL:ABOVE_GROUND": 6800.0,                 # 部位を問わない既定
            "CORE:NORMAL:ABOVE_GROUND:COLUMN": 7200.0,          # 柱だけ部位別
        })
        data = await InternalBreakdownExportService.rows(db=db, project_id=uuid4())

        core = next(s for s in data["sections"] if s["key"] == "core")
        by_part = {(r["floor_name"], r["part_group"]): r for r in core["rows"]}

        col = by_part[("1F", "COLUMN")]
        assert col["unit_price"] == 7200.0
        assert col["unit_price_is_fallback"] is False
        assert col["unit_price_key"] == "CORE:NORMAL:ABOVE_GROUND:COLUMN"

        beam = by_part[("1F", "BEAM")]
        assert beam["unit_price"] == 6800.0
        assert beam["unit_price_is_fallback"] is True, "旧キーに落ちたことが画面に出ていない"
        assert beam["unit_price_key"] == "CORE:NORMAL:ABOVE_GROUND"
        assert beam["unit_price_key_expected"] == "CORE:NORMAL:ABOVE_GROUND:BEAM"
        assert beam["unit_price_missing"] is False  # 金額は出る（未設定ではない）

    @pytest.mark.asyncio
    async def test_excel_notes_the_fallback(self, mock_estimation, mock_price_map):
        """Excel の備考にも「どのキーの単価を使ったか」が出る"""
        results, members, adopted = _fake_project(TWO_FLOOR_SPEC)
        breakdown = build_breakdown_rows(results, members, adopted)
        mock_estimation(by_breakdown=breakdown,
                        by_classification=rollup_classification(breakdown),
                        total_formwork=TWO_FLOOR_TOTAL)
        db = mock_price_map({"CORE:NORMAL:ABOVE_GROUND": 6800.0})
        out = await InternalBreakdownExportService.export(
            db=db, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        col_row = _find_first_row_with_value(ws, 2, "柱")
        assert ws.cell(row=col_row, column=6).value == 6800.0
        assert "CORE:NORMAL:ABOVE_GROUND" in str(ws.cell(row=col_row, column=8).value or "")


class TestLegacySummaryStillWorks:
    """by_breakdown を持たない summary（段階3-1 以前の形）でも従来どおり出る

    保存済みの計算結果や、by_classification だけを組む既存テスト・既存呼び出しが
    段階3-1 で落ちないことを固定する。階が無いので階見出し・階小計は出ない。
    """

    @pytest.mark.asyncio
    async def test_legacy_layout_is_unchanged(self, mock_estimation):
        mock_estimation(CORE_TWO_ROWS)
        out = await InternalBreakdownExportService.export(
            db=None, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        # 旧レイアウト（データ2行 → 小計 → 空行 → 合計）のまま
        assert ws.cell(row=6, column=2).value == "普通型枠"
        assert ws.cell(row=6, column=3).value == "基礎部"
        assert ws.cell(row=8, column=2).value == "型枠工事 小計"
        assert ws.cell(row=8, column=4).value == "=SUM(D6:D7)"
        assert _find_first_row_with_value(ws, 2, "小計") == 8, "階小計が挟まっている"

    @pytest.mark.asyncio
    async def test_legacy_rows_have_the_new_fields_as_null(self, mock_estimation):
        """画面側が行の種類で分岐しなくて済むよう、欄は常に存在する"""
        mock_estimation(CORE_TWO_ROWS)
        data = await InternalBreakdownExportService.rows(db=None, project_id=uuid4())

        for section in data["sections"]:
            for r in section["rows"]:
                assert "floor_name" in r and "part_group" in r
                assert r["floor_name"] is None and r["part_group"] is None


class TestGrandTotalAreaSection:
    """総合計の数量列は「面積のセクション」だけを足す

    実害の芽（2026-08-03 段階3-1 の作業中に発見して直した）:
        旧実装は総合計の D 列を `subtotal_rows[:2]`＝「先頭2つの小計」で組み、
        コメントには「コア型枠 + 特殊型枠」と書いてあった。
        特殊型枠が無い案件では 2 番目が **補助項目**（単位 m・箇所）の小計になる。
        現状は補助項目の小計に D 値を書いていないため合計は偶然合っていたが、
        補助項目に数量小計を足した瞬間に m と m² が加算される。
    """

    @pytest.mark.asyncio
    async def test_total_area_excludes_non_area_sections(self, mock_estimation):
        """特殊型枠が無く補助項目がある構成で、D 列がコア型枠の小計だけを参照する"""
        mock_estimation(
            CORE_TWO_ROWS,
            auxiliary_items=[
                {"name": "打継目地棒", "basis": "壁延長", "quantity": 50.0, "unit": "m"}],
        )
        out = await InternalBreakdownExportService.export(
            db=None, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        core_sub = _find_first_row_with_value(ws, 2, "型枠工事 小計")
        aux_sub = _find_first_row_with_value(ws, 2, "補助項目 小計")
        total_row = _find_first_row_with_value(ws, 2, "合計")

        assert ws.cell(row=total_row, column=4).value == f"=D{core_sub}"
        assert f"D{aux_sub}" not in str(ws.cell(row=total_row, column=4).value), \
            "単位の違う補助項目（m）の小計が面積合計に足されている"
        # 金額（G）は全セクションを足す（こちらは単位が円で共通）
        assert f"G{aux_sub}" in str(ws.cell(row=total_row, column=7).value)

    @pytest.mark.asyncio
    async def test_total_area_includes_special_formwork(self, mock_estimation):
        """特殊型枠は面積なので D 列に入る"""
        mock_estimation(
            CORE_TWO_ROWS,
            special_formwork=[{"type": "MIZ", "label": "溝型枠", "formwork_area": 2.0}],
            auxiliary_items=[
                {"name": "打継目地棒", "basis": "壁延長", "quantity": 50.0, "unit": "m"}],
        )
        out = await InternalBreakdownExportService.export(
            db=None, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        core_sub = _find_first_row_with_value(ws, 2, "型枠工事 小計")
        sp_sub = _find_first_row_with_value(ws, 2, "特殊型枠 小計")
        total_row = _find_first_row_with_value(ws, 2, "合計")
        assert ws.cell(row=total_row, column=4).value == f"=D{core_sub}+D{sp_sub}"


# ============================================================
# 段階3-2: 支保工の階高区分
# ============================================================
#
# 何を守るか（この3つが崩れると金額が根拠なく動く）:
#   1. 階高から決まる区分が単価キーの末尾に入り、階高の違う階に違う単価が当たる
#   2. 階高が未入力の階は **区分を推測しない**。「階高未設定」として別掲し警告する
#   3. 区分で割っても **総量は1 m² も動かない**（1行が複数行に割れるだけ）

from src.services.breakdown_axes import (  # noqa: E402
    SUPPORT_HEIGHT_UNSET_LABEL,
    parse_band_thresholds,
    support_height_band,
    support_height_band_label,
    support_height_bands,
)

# 階高 3.0m の 1F と 4.2m の 2F。数量は TWO_FLOOR_SPEC と同じ 1000.00 m²
TWO_FLOOR_HEIGHTS = {"f1": 3.0, "f2": 4.2}
# 2F だけ階高を入れた（1F は未入力）。「一部だけ未設定」の実データに近い形
PARTIAL_HEIGHTS = {"f2": 4.2}


class TestSupportHeightBand:
    """階高 → 区分の対応（既定の刻み 3.5 / 4.5・仮）"""

    def test_below_first_threshold(self):
        """階高 3.0 は 〜3.5m 区分"""
        assert support_height_band(3.0) == "H3500"
        assert support_height_band_label("H3500") == "階高〜3.5m"

    def test_middle_band(self):
        """階高 4.0 は 3.5〜4.5m 区分"""
        assert support_height_band(4.0) == "H4500"
        assert support_height_band_label("H4500") == "階高3.5〜4.5m"

    def test_above_last_threshold(self):
        """階高 5.0 は 4.5m〜 区分（この製品が拾えていなかった高い階）"""
        assert support_height_band(5.0) == "H4500OVER"
        assert support_height_band_label("H4500OVER") == "階高4.5m〜"

    def test_boundary_belongs_to_lower_band(self):
        """境界ちょうどは下の区分（3.5 → 〜3.5m / 4.5 → 3.5〜4.5m）

        どちらに寄せるかを決めておかないと、図面の丸め方ひとつで
        同じ建物が違う単価になる。
        """
        assert support_height_band(3.5) == "H3500"
        assert support_height_band(4.5) == "H4500"

    def test_unset_is_not_guessed(self):
        """未入力・読めない値・0以下は区分を作らない（推測しない）

        NaN / inf を落とすのは、比較が全部 False になって素通りすると
        最上位区分（4.5m〜）に化けるため。読めない値が **最も高い割増の区分**へ
        黙って入るのは、この製品でいちばんやってはいけない壊れ方。
        """
        for value in (None, "", "とても高い", 0, -1, float("nan"), float("inf")):
            assert support_height_band(value) is None, f"{value!r} から区分を推測している"
        assert support_height_band_label(None) == SUPPORT_HEIGHT_UNSET_LABEL

    def test_thresholds_are_configurable(self):
        """刻みは設定で変えられる（既定値は仮＝確定値として焼き付けない）"""
        bands = support_height_bands((3.0, 4.0, 5.0))
        assert [code for code, _ in bands] == ["H3000", "H4000", "H5000", "H5000OVER"]
        assert support_height_band(3.2, thresholds=(3.0, 4.0, 5.0)) == "H4000"

    def test_broken_setting_raises_instead_of_falling_back(self):
        """不正な設定は黙って既定へ戻さず例外にする

        黙って戻すと、刻みを変えたつもりの人が別の刻みの単価で見積を出す。
        """
        for bad in ("", "3.5,abc", "4.5,3.5", "3.5,3.5", "-1", "inf", "nan",
                    # mm へ丸めると同じコードになる＝2つの区分が1つの単価を共有する
                    "3.5,3.5001"):
            with pytest.raises(ValueError):
                parse_band_thresholds(bad)


class TestBreakdownSplitsByStoryHeight:
    """階高の違う階に、違う階高区分の単価キーが立つ"""

    def test_rows_carry_the_band_of_their_floor(self):
        """階高 3.0 の 1F は H3500、4.2 の 2F は H4500 になる"""
        results, members, adopted = _fake_project(TWO_FLOOR_SPEC, TWO_FLOOR_HEIGHTS)
        rows = build_breakdown_rows(results, members, adopted)

        bands = {r["floor_name"]: r["support_height_band"] for r in rows}
        assert bands == {"1F": "H3500", "2F": "H4500"}, (
            "階高の違う階が同じ区分になっている（＝同一単価で拾われる）")

    def test_item_key_includes_the_band(self):
        """単価キーの末尾に区分が入り、階ごとに別のキーになる"""
        results, members, adopted = _fake_project(TWO_FLOOR_SPEC, TWO_FLOOR_HEIGHTS)
        rows = build_breakdown_rows(results, members, adopted)

        by_floor_part = {(r["floor_name"], r["part_group"]): r for r in rows}
        assert by_floor_part[("1F", "COLUMN")]["item_key"] == \
            "CORE:NORMAL:ABOVE_GROUND:COLUMN:H3500"
        assert by_floor_part[("2F", "COLUMN")]["item_key"] == \
            "CORE:NORMAL:ABOVE_GROUND:COLUMN:H4500"

    def test_different_bands_get_different_prices(self):
        """階高区分ごとに登録した単価が、その階だけに当たる

        これが効かないと、階高 5m の建物と 2.8m の建物が同一単価のままになる
        （段階3-2 が直そうとしている状態そのもの）。
        """
        results, members, adopted = _fake_project(TWO_FLOOR_SPEC, TWO_FLOOR_HEIGHTS)
        rows = build_breakdown_rows(results, members, adopted)
        price_map = {
            "CORE:NORMAL:ABOVE_GROUND": 6800.0,                      # 部位共通（旧キー）
            "CORE:NORMAL:ABOVE_GROUND:COLUMN:H4500": 8200.0,         # 高い階の柱だけ
        }
        prices = {}
        for r in rows:
            price, matched = resolve_price(price_map, r["item_key_candidates"])
            prices[(r["floor_name"], r["part_group"])] = (price, matched)

        assert prices[("2F", "COLUMN")] == (
            8200.0, "CORE:NORMAL:ABOVE_GROUND:COLUMN:H4500")
        # 階高の低い 1F の柱は割増しない（旧キーの単価のまま）
        assert prices[("1F", "COLUMN")] == (6800.0, "CORE:NORMAL:ABOVE_GROUND")

    def test_quantity_is_unchanged_by_the_new_axis(self):
        """階高区分を足しても総量は動かない（この段階の中心的な不変条件）"""
        with_h = build_breakdown_rows(*_fake_project(TWO_FLOOR_SPEC, TWO_FLOOR_HEIGHTS))
        without_h = build_breakdown_rows(*_fake_project(TWO_FLOOR_SPEC))

        assert round(sum(r["formwork_area"] for r in with_h), 2) == TWO_FLOOR_TOTAL
        assert round(sum(r["formwork_area"] for r in without_h), 2) == TWO_FLOOR_TOTAL
        # 行数も部材の割り付けも変わらない（階高は階ごとに1つなので既に階で割れている）
        assert len(with_h) == len(without_h)
        listed = [mid for r in with_h for mid in r["member_ids"]]
        assert len(listed) == len(set(listed)) == len(_fake_project(TWO_FLOOR_SPEC)[1])


class TestStoryHeightUnsetIsNotGuessed:
    """階高が未入力の階は区分を推測せず、別掲＋警告する"""

    def test_unset_floor_has_no_band(self):
        """階高未入力の階は band が None のまま（elevation の差から作らない）

        1F(標高0.0) と 2F(標高3.5) の差は 3.5 で、いかにも階高に見える。
        そこから区分を作ってしまうと、飛び飛びの階を取り込んだ案件で
        黙って別の区分の単価が当たる。
        """
        results, members, adopted = _fake_project(TWO_FLOOR_SPEC)  # 階高は渡さない
        rows = build_breakdown_rows(results, members, adopted)

        assert all(r["support_height_band"] is None for r in rows)
        assert all(r["support_height_missing"] is True for r in rows)
        # 単価キーは階高の1つ手前で打ち切られる＝段階3-1 と同じキー（旧単価が生きる）
        assert all(not r["item_key"].endswith(("H3500", "H4500", "H4500OVER"))
                   for r in rows)

    def test_unset_floor_is_listed_separately_from_set_floors(self):
        """一部の階だけ階高を入れた場合、未設定の階は混ざらず別掲される"""
        results, members, adopted = _fake_project(TWO_FLOOR_SPEC, PARTIAL_HEIGHTS)
        rows = build_breakdown_rows(results, members, adopted)

        by_floor = {}
        for r in rows:
            by_floor.setdefault(r["floor_name"], set()).add(r["support_height_band"])
        assert by_floor["1F"] == {None}, "階高未設定の階に区分が付いている"
        assert by_floor["2F"] == {"H4500"}
        # 未設定の行だけが警告対象（設定済みの階まで巻き込まない）
        assert {r["floor_name"] for r in rows if r["support_height_missing"]} == {"1F"}

    def test_unset_falls_back_to_the_part_price_and_says_so(self):
        """未設定でも登録済みの単価は引ける（黙って 0 円にしない）が、警告は残る"""
        results, members, adopted = _fake_project(TWO_FLOOR_SPEC)
        rows = build_breakdown_rows(results, members, adopted)
        col = next(r for r in rows if r["part_group"] == "COLUMN")

        price, matched = resolve_price(
            {"CORE:NORMAL:ABOVE_GROUND:COLUMN": 7200.0}, col["item_key_candidates"])
        assert price == 7200.0
        assert matched == "CORE:NORMAL:ABOVE_GROUND:COLUMN"
        assert col["support_height_missing"] is True

    @pytest.mark.asyncio
    async def test_excel_warns_on_unset_rows(self, mock_estimation):
        """Excel の備考・小計・合計・冒頭サマリに「階高未設定」が出る"""
        results, members, adopted = _fake_project(TWO_FLOOR_SPEC, PARTIAL_HEIGHTS)
        breakdown = build_breakdown_rows(results, members, adopted)
        mock_estimation(by_breakdown=breakdown,
                        by_classification=rollup_classification(breakdown),
                        total_formwork=TWO_FLOOR_TOTAL)
        out = await InternalBreakdownExportService.export(
            db=None, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        # 1F の行（未設定）は備考に警告が入り、2F の行（設定済み）には入らない
        notes_1f = [str(ws.cell(row=r, column=8).value or "")
                    for r in range(1, ws.max_row + 1)
                    if ws.cell(row=r, column=1).value == "1F"]
        notes_2f = [str(ws.cell(row=r, column=8).value or "")
                    for r in range(1, ws.max_row + 1)
                    if ws.cell(row=r, column=1).value == "2F"]
        assert notes_1f and all(SUPPORT_HEIGHT_UNSET_LABEL in n for n in notes_1f)
        assert notes_2f and not any(SUPPORT_HEIGHT_UNSET_LABEL in n for n in notes_2f)

        # 1F は 基礎 / 柱 / 梁 の 3 行
        assert f"{SUPPORT_HEIGHT_UNSET_LABEL} 3 件" in str(
            ws.cell(row=_find_first_row_with_value(ws, 2, "型枠工事 小計"),
                    column=8).value or "")
        assert SUPPORT_HEIGHT_UNSET_LABEL in str(
            ws.cell(row=_find_first_row_with_value(ws, 2, "合計"), column=8).value or "")
        summary = str(ws.cell(row=SUMMARY_ROW, column=1).value or "")
        assert SUPPORT_HEIGHT_UNSET_LABEL in summary, f"冒頭サマリに出ていない: {summary}"

    @pytest.mark.asyncio
    async def test_excel_shows_the_band_in_the_spec_column(self, mock_estimation):
        """区分が決まった行は品質・寸法に区分が併記される（未設定行には足さない）"""
        results, members, adopted = _fake_project(TWO_FLOOR_SPEC, PARTIAL_HEIGHTS)
        breakdown = build_breakdown_rows(results, members, adopted)
        mock_estimation(by_breakdown=breakdown,
                        by_classification=rollup_classification(breakdown),
                        total_formwork=TWO_FLOOR_TOTAL)
        out = await InternalBreakdownExportService.export(
            db=None, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        specs = {ws.cell(row=r, column=1).value: ws.cell(row=r, column=3).value
                 for r in range(1, ws.max_row + 1)
                 if ws.cell(row=r, column=2).value == "柱"}
        assert specs["2F"] == "普通型枠 地上部 階高3.5〜4.5m"
        # 未設定の階は元請へ出す仕様欄を汚さない（警告は備考側で出している）
        assert specs["1F"] == "普通型枠 地上部"

    @pytest.mark.asyncio
    async def test_excel_quantities_unchanged_by_height_axis(self, mock_estimation):
        """階高を入れても Excel のデータ行合計は 1000.00 のまま"""
        totals = []
        for heights in (None, PARTIAL_HEIGHTS, TWO_FLOOR_HEIGHTS):
            results, members, adopted = _fake_project(TWO_FLOOR_SPEC, heights)
            breakdown = build_breakdown_rows(results, members, adopted)
            mock_estimation(by_breakdown=breakdown,
                            by_classification=rollup_classification(breakdown),
                            total_formwork=TWO_FLOOR_TOTAL)
            out = await InternalBreakdownExportService.export(
                db=None, project_id=uuid4(), project_name="test")
            ws = _load_xlsx(out)["内訳書"]
            totals.append(round(sum(
                ws.cell(row=r, column=4).value or 0
                for r in range(1, ws.max_row + 1)
                if ws.cell(row=r, column=1).value in ("1F", "2F")), 2))

        assert totals == [TWO_FLOOR_TOTAL] * 3, (
            f"階高区分で総量が動いた（集計のバグ）: {totals}")

    @pytest.mark.asyncio
    async def test_rows_api_exposes_the_unset_flag(self, mock_estimation):
        """画面プレビューが「階高未設定」を行単位・全体件数の両方で受け取れる"""
        results, members, adopted = _fake_project(TWO_FLOOR_SPEC, PARTIAL_HEIGHTS)
        breakdown = build_breakdown_rows(results, members, adopted)
        mock_estimation(by_breakdown=breakdown,
                        by_classification=rollup_classification(breakdown),
                        total_formwork=TWO_FLOOR_TOTAL)
        data = await InternalBreakdownExportService.rows(db=None, project_id=uuid4())

        core = next(s for s in data["sections"] if s["key"] == "core")
        unset = [r for r in core["rows"] if r["support_height_missing"]]
        assert {r["floor_name"] for r in unset} == {"1F"}
        assert len(unset) == 3
        assert data["support_height_missing_count"] == 3
        # 単価未設定とは別勘定（直し方が違う）
        assert data["unit_price_missing_count"] == len(core["rows"])
        # いまの刻み（仮）が画面へ配られる＝画面が自前の文言を持たない
        assert "仮" in data["support_height_bands_note"]

        set_rows = [r for r in core["rows"] if not r["support_height_missing"]]
        assert all(r["support_height_band"] == "H4500" for r in set_rows)
        assert all(r["support_height_band_label"] == "階高3.5〜4.5m" for r in set_rows)
        assert all(r["support_height_m"] == 4.2 for r in set_rows)


class TestLegacyRowsAreNotWarnedAboutHeight:
    """階の概念を持たない旧形式に「階高未設定」を出さない

    直しようのない警告を出すと、消せる警告まで一緒に無視されるようになる。
    """

    @pytest.mark.asyncio
    async def test_legacy_summary_has_no_height_warning(self, mock_estimation):
        mock_estimation(CORE_TWO_ROWS)
        out = await InternalBreakdownExportService.export(
            db=None, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        assert SUPPORT_HEIGHT_UNSET_LABEL not in str(ws.cell(row=SUMMARY_ROW, column=1).value or "")
        for r in (6, 7):
            assert ws.cell(row=r, column=8).value == "単価未設定"

    @pytest.mark.asyncio
    async def test_legacy_rows_have_the_height_fields_as_null(self, mock_estimation):
        """画面側が行の種類で分岐しなくて済むよう、欄は常に存在する"""
        mock_estimation(CORE_TWO_ROWS)
        data = await InternalBreakdownExportService.rows(db=None, project_id=uuid4())

        for section in data["sections"]:
            for r in section["rows"]:
                assert r["support_height_band"] is None
                assert r["support_height_missing"] is False
        assert data["support_height_missing_count"] == 0


# ============================================================
# 法定福利費を労務費ベースへ（2026-08-03 段階3-5）
# ============================================================
#
# 何を守るテストか:
#   旧実装は `=IFERROR(合計金額 × F, 0)`。材料費・経費を含む **総額** に率を掛けており、
#   標準見積書の作法（労務費 × 法定保険料率）と違う。しかも率が未入力なら
#   0 円が「合計（法定福利費込み）」へ黙って入っていた。
#   ここで固定するのは次の2点:
#     ① 課税標準が **労務費合計**（J 列の合計）であること。総額（G）を参照しない
#     ② 労務比率が未設定なら **金額を出さない**（空欄＋注記）。0 円で通さない
#
# 労務比率の実値は檀社長の単価表ヒアリング（G-4）待ちで未確定。
# テストの 0.55 等は「比率を入れる場所が機能するか」を確かめるための任意の値で、
# 製品の既定値ではない（コードに既定値は無い＝入れなければ金額は出ない）。


def _welfare_row(ws) -> int:
    """法定福利費の行番号（B列で探す）"""
    from src.services.internal_breakdown_export_service import LEGAL_WELFARE_LABEL
    row = _find_first_row_with_value(ws, 2, LEGAL_WELFARE_LABEL)
    assert row is not None, "法定福利費の行が出力されていない"
    return row


class TestLaborCostColumn:
    """労務費の列（I: 労務比率 / J: うち労務費）"""

    @pytest.mark.asyncio
    async def test_headers_have_labor_columns(self, mock_estimation):
        """見出しに労務比率・うち労務費が出る（既存の A〜H は動かさない）"""
        mock_estimation([])
        out = await InternalBreakdownExportService.export(
            db=None, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        assert ws.cell(row=4, column=8).value == "備考", "既存の列位置が動いている"
        assert ws.cell(row=4, column=9).value == "労務比率"
        assert ws.cell(row=4, column=10).value == "うち労務費"

    @pytest.mark.asyncio
    async def test_labor_cost_is_amount_times_ratio(self, mock_estimation, mock_price_map):
        """行の労務費は「金額 × 労務比率」（数量×単価×比率ではなく金額の内数）"""
        mock_estimation(CORE_TWO_ROWS)
        db = mock_price_map(
            {"CORE:NORMAL:FOUNDATION": 6800.0, "CORE:NORMAL:ABOVE_GROUND": 5900.0},
            {"CORE:NORMAL:FOUNDATION": 0.55, "CORE:NORMAL:ABOVE_GROUND": 0.55})
        out = await InternalBreakdownExportService.export(
            db=db, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        for r in (6, 7):
            assert ws.cell(row=r, column=9).value == 0.55
            # ⚠ Excel は空白セルを掛け算で 0 にする。IFERROR では比率未入力の行に
            # 0 円が出て「労務費 0 円」と区別できないため、IF で空欄を先に見る
            assert ws.cell(row=r, column=10).value == f'=IF(I{r}="","",G{r}*I{r})'

    @pytest.mark.asyncio
    async def test_missing_ratio_leaves_the_cell_empty_and_marked(
            self, mock_estimation, mock_price_map):
        """比率が未設定の行は空欄のまま（0 を書かない）＋単価未設定と同じ書式で塗る"""
        mock_estimation(CORE_TWO_ROWS)
        db = mock_price_map(
            {"CORE:NORMAL:FOUNDATION": 6800.0, "CORE:NORMAL:ABOVE_GROUND": 5900.0},
            {"CORE:NORMAL:FOUNDATION": 0.55})
        out = await InternalBreakdownExportService.export(
            db=db, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        assert ws.cell(row=7, column=9).value is None, "比率未設定なのに値が入っている"
        assert ws.cell(row=7, column=9).fill.start_color.rgb.endswith("FFC7CE")
        # 備考（H列）は汚さない（全行に同じ文が並ぶと本当の警告が埋もれる）
        assert not ws.cell(row=7, column=8).value

    @pytest.mark.asyncio
    async def test_labor_subtotal_sums_the_labor_column(
            self, mock_estimation, mock_price_map):
        """小計・合計の労務費は J 列（労務費）の合計＝金額列を混ぜない"""
        mock_estimation(CORE_TWO_ROWS)
        db = mock_price_map(
            {"CORE:NORMAL:FOUNDATION": 6800.0, "CORE:NORMAL:ABOVE_GROUND": 5900.0},
            {"CORE:NORMAL:FOUNDATION": 0.55, "CORE:NORMAL:ABOVE_GROUND": 0.55})
        out = await InternalBreakdownExportService.export(
            db=db, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        subtotal_row = _find_first_row_with_value(ws, 2, "型枠工事 小計")
        assert ws.cell(row=subtotal_row, column=10).value == (
            '=IF(COUNT(J6:J7)=0,"",SUM(J6:J7))')
        total_row = _find_first_row_with_value(ws, 2, "合計")
        assert ws.cell(row=total_row, column=10).value == (
            f'=IF(COUNT(J{subtotal_row})=0,"",SUM(J{subtotal_row}))')


class TestLegalWelfareIsLaborBased:
    """法定福利費が「労務費合計 × 率」で出る（総額ベースをやめた）"""

    @pytest.mark.asyncio
    async def test_welfare_is_calculated_from_the_labor_total(
            self, mock_estimation, mock_price_map):
        """課税標準は労務費合計（J列の合計）。総額（G）を参照しない"""
        mock_estimation(CORE_TWO_ROWS)
        db = mock_price_map(
            {"CORE:NORMAL:FOUNDATION": 6800.0, "CORE:NORMAL:ABOVE_GROUND": 5900.0},
            {"CORE:NORMAL:FOUNDATION": 0.55, "CORE:NORMAL:ABOVE_GROUND": 0.55})
        out = await InternalBreakdownExportService.export(
            db=db, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        total_row = _find_first_row_with_value(ws, 2, "合計")
        w = _welfare_row(ws)
        # 数量欄に労務費合計を置き、単価欄（F）の率を掛ける＝紙の上で検算できる
        assert ws.cell(row=w, column=4).value == f"=J{total_row}"
        assert ws.cell(row=w, column=5).value == "円"
        assert ws.cell(row=w, column=7).value == f'=IF(F{w}="","",D{w}*F{w})'
        # 旧実装（総額 × 率）に戻っていないこと
        assert f"G{total_row}" not in str(ws.cell(row=w, column=7).value)

    @pytest.mark.asyncio
    async def test_rate_not_entered_shows_nothing_instead_of_zero(
            self, mock_estimation, mock_price_map):
        """率が未入力の間は 0 円を出さない（IFERROR(...,0) に戻っていない）"""
        mock_estimation(CORE_TWO_ROWS)
        db = mock_price_map(
            {"CORE:NORMAL:FOUNDATION": 6800.0, "CORE:NORMAL:ABOVE_GROUND": 5900.0},
            {"CORE:NORMAL:FOUNDATION": 0.55, "CORE:NORMAL:ABOVE_GROUND": 0.55})
        out = await InternalBreakdownExportService.export(
            db=db, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        w = _welfare_row(ws)
        assert ws.cell(row=w, column=6).value is None, "率に既定値を入れている"
        assert ",0)" not in str(ws.cell(row=w, column=7).value), "未入力で 0 円が出る式"
        assert "率" in str(ws.cell(row=w, column=8).value or "")

    @pytest.mark.asyncio
    async def test_total_uses_sum_so_the_blank_rate_does_not_break_it(
            self, mock_estimation, mock_price_map):
        """合計は SUM で組む（空欄の法定福利費・安全衛生経費で #VALUE! にしない）

        2026-08-12 G-3 で安全衛生経費の行を足したため、合算対象が3つになった。
        SUM は空欄・文字列を無視するので、率が未入力の経費があっても
        「その経費ぶんだけ入っていない合計」が出る（エラーにならない）。
        """
        mock_estimation(CORE_TWO_ROWS)
        db = mock_price_map(
            {"CORE:NORMAL:FOUNDATION": 6800.0, "CORE:NORMAL:ABOVE_GROUND": 5900.0},
            {"CORE:NORMAL:FOUNDATION": 0.55, "CORE:NORMAL:ABOVE_GROUND": 0.55})
        out = await InternalBreakdownExportService.export(
            db=db, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        total_row = _find_first_row_with_value(ws, 2, "合計")
        w = _welfare_row(ws)
        final_row = _find_first_row_with_value(ws, 2, "合計（法定福利費込み）")
        assert final_row is not None, "労務比率が入っているのに『込み』の合計が出ていない"
        s = _find_first_row_with_value(ws, 2, "安全衛生経費")
        assert s is not None, "安全衛生経費の行が出ていない（制度上の内訳明示の対象）"
        assert ws.cell(row=final_row, column=7).value == f"=SUM(G{total_row},G{w},G{s})"


class TestLaborRatioUnsetIsNotSilent:
    """労務比率が未設定なら金額を出さず「労務比率未設定」と明示する

    0 円で黙って通すのが、この製品が潰している沈黙そのもの。
    """

    @pytest.mark.asyncio
    async def test_no_amount_and_an_explicit_note(self, mock_estimation, mock_price_map):
        """単価は入っているが労務比率が無い＝法定福利費は空欄＋注記"""
        mock_estimation(CORE_TWO_ROWS)
        db = mock_price_map({"CORE:NORMAL:FOUNDATION": 6800.0,
                             "CORE:NORMAL:ABOVE_GROUND": 5900.0})
        out = await InternalBreakdownExportService.export(
            db=db, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        w = _welfare_row(ws)
        assert ws.cell(row=w, column=7).value is None, "比率未設定なのに金額の式がある"
        assert ws.cell(row=w, column=4).value is None
        assert "労務比率未設定" in str(ws.cell(row=w, column=8).value or "")
        # 件数（2行とも未設定）を合計・冒頭サマリでも申告する
        total_row = _find_first_row_with_value(ws, 2, "合計")
        assert "労務比率未設定 2 件" in str(ws.cell(row=total_row, column=8).value or "")
        assert "労務比率未設定" in str(ws.cell(row=SUMMARY_ROW, column=1).value or "")

    @pytest.mark.asyncio
    async def test_total_does_not_claim_to_include_welfare(
            self, mock_estimation, mock_price_map):
        """計上できていないのに「（法定福利費込み）」と名乗らない（紙の上の嘘を作らない）"""
        mock_estimation(CORE_TWO_ROWS)
        db = mock_price_map({"CORE:NORMAL:FOUNDATION": 6800.0,
                             "CORE:NORMAL:ABOVE_GROUND": 5900.0})
        out = await InternalBreakdownExportService.export(
            db=db, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        assert _find_first_row_with_value(ws, 2, "合計（法定福利費込み）") is None
        assert _find_first_row_with_value(ws, 2, "合計（法定福利費を含みません）") is not None

    @pytest.mark.asyncio
    async def test_partial_ratio_does_not_produce_a_short_amount(
            self, mock_estimation, mock_price_map):
        """一部の行だけ比率が入っている状態でも金額を出さない

        欠けたぶんだけ小さい法定福利費が「計算済みの金額」として出るのが最悪。
        """
        mock_estimation(CORE_TWO_ROWS)
        db = mock_price_map(
            {"CORE:NORMAL:FOUNDATION": 6800.0, "CORE:NORMAL:ABOVE_GROUND": 5900.0},
            {"CORE:NORMAL:FOUNDATION": 0.55})
        out = await InternalBreakdownExportService.export(
            db=db, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        w = _welfare_row(ws)
        assert ws.cell(row=w, column=7).value is None
        assert "労務比率未設定 1 件" in str(ws.cell(row=w, column=8).value or "")

    @pytest.mark.asyncio
    async def test_missing_price_row_is_not_counted_twice(
            self, mock_estimation, mock_price_map):
        """単価が無い行を労務比率未設定に数えない（同じ入力漏れを2件にしない）"""
        mock_estimation(CORE_TWO_ROWS)
        db = mock_price_map({"CORE:NORMAL:FOUNDATION": 6800.0},
                            {"CORE:NORMAL:FOUNDATION": 0.55})
        out = await InternalBreakdownExportService.export(
            db=db, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        total_note = str(ws.cell(
            row=_find_first_row_with_value(ws, 2, "合計"), column=8).value or "")
        assert "単価未設定・0円 1 件" in total_note
        assert "労務比率未設定" not in total_note, (
            "単価が無い行を労務比率未設定にも数えている（直しても件数が合わなくなる）")

    def test_blocked_predicate_boundaries(self):
        """判定関数の境界を1か所で固定する（Excel と画面が共有する唯一の判定）"""
        from src.services.internal_breakdown_export_service import is_labor_blocked

        assert is_labor_blocked(0, 0) is True     # 1行も比率が入っていない
        assert is_labor_blocked(1, 5) is True     # 1行でも欠ければ合計が欠ける
        assert is_labor_blocked(0, 1) is False    # 全行に入っている


class TestLaborRatioSaysWhereToFixIt:
    """「どの行に労務比率を入れれば直るか」を製品が言う（2026-08-03 段階3 是正）

    労務比率は単価と違い **フォールバックしない**（単価が当たったキーの行の比率だけ使う）。
    そのため「（部位共通）の6項目に入れれば全行に効く」という管理画面の案内は
    事実と違い、案内どおりに入れても法定福利費が永久に出ない状態が起き得た:
      - 補助項目 / 特殊型枠 / 打込み金物は CORE の外
      - 部位別・階高別の単価を1件でも登録すると当たりキーがそちらへ移る
    にもかかわらず、製品は件数（労務比率未設定 N 件）しか出さず、
    どの item_key へ入れれば直るかを一切表示していなかった。
    カタログは約400行あるので、利用者に当たりキーを突き止める手段が無い＝
    機能が出荷状態のまま有効化できない。
    """

    def test_hint_names_the_key_and_says_how_many_more(self):
        from src.services.internal_breakdown_export_service import (
            LABOR_RATIO_KEY_HINT_LIMIT,
            labor_ratio_hint,
            SUMMARY_ROW,
)

        assert labor_ratio_hint([]) == ""
        assert labor_ratio_hint([None, ""]) == ""
        one = labor_ratio_hint(["CORE:NORMAL:ABOVE_GROUND:WALL"])
        assert "CORE:NORMAL:ABOVE_GROUND:WALL" in one
        # 重複は畳む（同じ行を何度も書かない）
        assert labor_ratio_hint(["AUX:運搬費", "AUX:運搬費"]).count("AUX:運搬費") == 1
        # 多すぎるときも「隠した件数」を必ず出す（黙って切り捨てない）
        many = [f"AUX:項目{i}" for i in range(LABOR_RATIO_KEY_HINT_LIMIT + 3)]
        assert f"ほか {3} 件" in labor_ratio_hint(many)

    @pytest.mark.asyncio
    async def test_row_carries_the_key_to_fix(self, mock_estimation, mock_price_map):
        """行ごとに「入力先の行」が付く。**旧キーに落ちた行はその落ちた先**を指す

        部位共通に入れれば効くと信じている人が最も踏み抜く箇所。
        """
        mock_estimation(CORE_TWO_ROWS)
        db = mock_price_map({"CORE:NORMAL:FOUNDATION": 6800.0,
                             "CORE:NORMAL:ABOVE_GROUND": 5900.0})
        data = await InternalBreakdownExportService.rows(db=db, project_id=uuid4())

        core = next(s for s in data["sections"] if s["key"] == "core")
        keys = [r["labor_ratio_key"] for r in core["rows"]]
        assert keys == ["CORE:NORMAL:FOUNDATION", "CORE:NORMAL:ABOVE_GROUND"]
        assert set(data["labor_ratio_missing_keys"]) == set(keys)
        for k in keys:
            assert k in data["labor_ratio_hint"]

    @pytest.mark.asyncio
    async def test_part_price_moves_where_the_ratio_must_go(
            self, mock_estimation, mock_price_map):
        """部位別の単価を1件入れると、比率の入力先もその行へ移る

        ここが表示されないと「部位共通に比率を入れたのに直らない」が起きる
        （管理画面の旧案内どおりに入力しても法定福利費が永久に出ない状態）。
        """
        results, members, adopted = _fake_project(TWO_FLOOR_SPEC)
        breakdown = build_breakdown_rows(results, members, adopted)
        mock_estimation(by_breakdown=breakdown,
                        by_classification=rollup_classification(breakdown),
                        total_formwork=TWO_FLOOR_TOTAL)
        # 部位共通に単価と比率、柱だけ部位別の単価（比率は未入力）
        db = mock_price_map(
            {"CORE:NORMAL:ABOVE_GROUND": 6800.0,
             "CORE:NORMAL:FOUNDATION": 6800.0,
             "CORE:NORMAL:ABOVE_GROUND:COLUMN": 7100.0},
            {"CORE:NORMAL:ABOVE_GROUND": 0.55, "CORE:NORMAL:FOUNDATION": 0.55})
        data = await InternalBreakdownExportService.rows(db=db, project_id=uuid4())

        core = next(s for s in data["sections"] if s["key"] == "core")
        columns = [r for r in core["rows"] if r["part_group"] == "COLUMN"]
        assert columns, "柱の行が無い"
        for r in columns:
            assert r["unit_price"] == 7100.0
            assert r["labor_ratio_missing"] is True, (
                "部位共通に入れた比率が部位別単価の行へ流用されている（推測で金額が動く）")
            assert r["labor_ratio_key"] == "CORE:NORMAL:ABOVE_GROUND:COLUMN"
        # 柱以外は部位共通の比率がそのまま効く（当たりキーが同じなので）
        assert any(r["labor_ratio"] == 0.55 for r in core["rows"]
                   if r["part_group"] != "COLUMN")
        assert data["labor_ratio_missing_keys"] == ["CORE:NORMAL:ABOVE_GROUND:COLUMN"]
        assert "CORE:NORMAL:ABOVE_GROUND:COLUMN" in data["labor_ratio_hint"]

    @pytest.mark.asyncio
    async def test_excel_prints_where_to_enter_the_ratio(
            self, mock_estimation, mock_price_map):
        """Excel だけ受け取った人にも直し方が届く（画面と同じ文言）"""
        mock_estimation(CORE_TWO_ROWS)
        db = mock_price_map({"CORE:NORMAL:FOUNDATION": 6800.0,
                             "CORE:NORMAL:ABOVE_GROUND": 5900.0})
        out = await InternalBreakdownExportService.export(
            db=db, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        welfare_note = str(ws.cell(row=_welfare_row(ws), column=8).value or "")
        summary = str(ws.cell(row=SUMMARY_ROW, column=1).value or "")
        for text in (welfare_note, summary):
            assert "CORE:NORMAL:FOUNDATION" in text, (
                f"労務比率をどの行に入れればよいか書かれていない: {text!r}")


class TestRowsApiExposesLabor:
    """画面プレビュー（rows）にも労務費が出る＝Excel と食い違わない"""

    @pytest.mark.asyncio
    async def test_rows_carry_labor_cost(self, mock_estimation, mock_price_map):
        mock_estimation(CORE_TWO_ROWS)
        db = mock_price_map(
            {"CORE:NORMAL:FOUNDATION": 6800.0, "CORE:NORMAL:ABOVE_GROUND": 5900.0},
            {"CORE:NORMAL:FOUNDATION": 0.5, "CORE:NORMAL:ABOVE_GROUND": 0.5})
        data = await InternalBreakdownExportService.rows(db=db, project_id=uuid4())

        core = next(s for s in data["sections"] if s["key"] == "core")
        # 100 m² × 6800 円 × 0.5 / 200 m² × 5900 円 × 0.5
        assert core["rows"][0]["labor_cost"] == 340000.0
        assert core["rows"][1]["labor_cost"] == 590000.0
        assert data["labor_total"] == 930000.0
        assert data["labor_ratio_missing_count"] == 0
        assert data["legal_welfare_blocked"] is False

    @pytest.mark.asyncio
    async def test_rows_report_unset_ratio(self, mock_estimation, mock_price_map):
        """比率未設定は labor_cost=None（0 を返さない）＋ blocked を明示"""
        mock_estimation(CORE_TWO_ROWS)
        db = mock_price_map({"CORE:NORMAL:FOUNDATION": 6800.0,
                             "CORE:NORMAL:ABOVE_GROUND": 5900.0})
        data = await InternalBreakdownExportService.rows(db=db, project_id=uuid4())

        core = next(s for s in data["sections"] if s["key"] == "core")
        assert all(r["labor_cost"] is None for r in core["rows"])
        assert all(r["labor_ratio_missing"] is True for r in core["rows"])
        assert data["labor_total"] is None, "労務費 0 円に見せている"
        assert data["labor_ratio_missing_count"] == 2
        assert data["legal_welfare_blocked"] is True
        assert "労務比率未設定" in data["legal_welfare_note"]


class TestLaborTotalIsBlankWhenNothingIsComputable:
    """労務比率が1つも入っていないとき、労務費合計を 0 円と書かない

    ⚠ Excel の型変換に依存する部分なので、式の形そのものを固定する。
    空白セル × 数値は Excel では 0（エラーではない）。SUM だけで組むと
    「労務費 0 円の工事」に見え、比率の入力漏れが数字の上から消える。
    """

    @pytest.mark.asyncio
    async def test_subtotal_is_blank_not_zero(self, mock_estimation, mock_price_map):
        mock_estimation(CORE_TWO_ROWS)
        db = mock_price_map({"CORE:NORMAL:FOUNDATION": 6800.0,
                             "CORE:NORMAL:ABOVE_GROUND": 5900.0})
        out = await InternalBreakdownExportService.export(
            db=db, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        subtotal_row = _find_first_row_with_value(ws, 2, "型枠工事 小計")
        formula = str(ws.cell(row=subtotal_row, column=10).value)
        assert formula.startswith('=IF(COUNT('), f"0 円が出る合計式: {formula}"
        assert '"",SUM(' in formula


# ============================================================
# 別途計上（2026-08-12 G-2）
# ============================================================
#
# なぜ足したか: 日本型枠工事業協会の標準見積内訳書は㎡建ての本体が 9 行に対し
# 別途計上が約 58 行あり、単位も m / ヶ所 / 本 が混在する。製品側には
# 補助項目 5 種・特殊型枠 7 種・打込み金物手間しか無く、アンカーボルト・
# スリーブ・複雑形状の割増などを書く場所が無かった（内訳書を別 Excel へ
# 転記して作り直す＝拾い漏れゼロと根拠の追跡がそこで切れる）。

_ADD_SECTION = "別途計上"
_ADD_SUBTOTAL = "別途計上 小計"


def _find_first_row_with_value_local(ws, col: int, value: str):
    for r in range(1, ws.max_row + 1):
        if ws.cell(row=r, column=col).value == value:
            return r
    return None


class TestAdditionalItems:

    @pytest.mark.asyncio
    async def test_no_items_means_no_section(self, mock_estimation):
        """行が1つも無ければセクションごと出ない＝既存案件の出力は1行も動かない"""
        mock_estimation([])
        out = await InternalBreakdownExportService.export(
            db=None, project_id=uuid4(), project_name="t")
        ws = _load_xlsx(out)["内訳書"]
        assert _find_first_row_with_value_local(ws, 2, _ADD_SECTION) is None

    @pytest.mark.asyncio
    async def test_output_is_byte_identical_without_items(self, mock_estimation):
        """別途計上を追加しても、行が無い案件の Excel は追加前と同じ構造

        「既存案件の出力を1行も動かさない」を行位置で確かめる。
        合計行の行番号が動いていなければ、間に行は挿さっていない。
        """
        mock_estimation([{"classification": "普通型枠", "part": "基礎部",
                          "area": 10.0, "count": 1}])
        out = await InternalBreakdownExportService.export(
            db=None, project_id=uuid4(), project_name="t")
        ws = _load_xlsx(out)["内訳書"]
        total_row = _find_first_row_with_value_local(ws, 2, "合計")
        assert total_row is not None
        # 別途計上を空リストで明示的に渡しても同じ行に来る
        mock_estimation([{"classification": "普通型枠", "part": "基礎部",
                          "area": 10.0, "count": 1}], additional_items=[])
        out2 = await InternalBreakdownExportService.export(
            db=None, project_id=uuid4(), project_name="t")
        ws2 = _load_xlsx(out2)["内訳書"]
        assert _find_first_row_with_value_local(ws2, 2, "合計") == total_row

    @pytest.mark.asyncio
    async def test_free_row_appears_with_inline_price(self, mock_estimation):
        """行に直接入れた単価が使われる（単価マスタに無くても金額が出る）

        自由行は利用者がその場で名前を付けるため、固定カタログの単価マスタに
        必ず存在しない。行に直接入れられないと器として成立しない。
        """
        mock_estimation([], additional_items=[{
            "name": "アンカーボルト取付", "spec": "M16",
            "quantity": 120, "unit": "ヶ所", "unit_price": 350,
            "labor_ratio": 0.8, "remark": "1〜3階分",
        }])
        out = await InternalBreakdownExportService.export(
            db=None, project_id=uuid4(), project_name="t")
        ws = _load_xlsx(out)["内訳書"]
        r = _find_first_row_with_value_local(ws, 2, "アンカーボルト取付")
        assert r is not None, "別途計上の行が出力されていない"
        assert ws.cell(row=r, column=3).value == "M16"
        assert ws.cell(row=r, column=4).value == 120
        assert ws.cell(row=r, column=5).value == "ヶ所"
        assert ws.cell(row=r, column=6).value == 350          # 単価
        assert ws.cell(row=r, column=7).value == f"=IFERROR(D{r}*F{r},0)"
        assert ws.cell(row=r, column=9).value == 0.8          # 労務比率
        assert "1〜3階分" in (ws.cell(row=r, column=8).value or "")

    @pytest.mark.asyncio
    async def test_unit_defaults_when_blank(self, mock_estimation):
        """単位が空なら「式」（協会内訳書にも単位の無い割増行がある）"""
        mock_estimation([], additional_items=[
            {"name": "複雑形状割増", "quantity": 1, "unit": ""}])
        out = await InternalBreakdownExportService.export(
            db=None, project_id=uuid4(), project_name="t")
        ws = _load_xlsx(out)["内訳書"]
        r = _find_first_row_with_value_local(ws, 2, "複雑形状割増")
        assert ws.cell(row=r, column=5).value == "式"

    @pytest.mark.asyncio
    async def test_nameless_row_is_not_output(self, mock_estimation):
        """名称が空の行は出さない（誰も読めない行が内訳書に並ぶ）"""
        mock_estimation([], additional_items=[
            {"name": "", "quantity": 5, "unit": "m"},
            {"name": "打継処理", "quantity": 3, "unit": "m", "unit_price": 100},
        ])
        out = await InternalBreakdownExportService.export(
            db=None, project_id=uuid4(), project_name="t")
        ws = _load_xlsx(out)["内訳書"]
        assert _find_first_row_with_value_local(ws, 2, "打継処理") is not None
        start = _find_first_row_with_value_local(ws, 2, _ADD_SECTION)
        sub = _find_first_row_with_value_local(ws, 2, _ADD_SUBTOTAL)
        # 見出しと小計の間は 1 行だけ＝名前なしの行は出ていない
        assert sub - start == 2

    @pytest.mark.asyncio
    async def test_zero_quantity_row_is_kept(self, mock_estimation):
        """数量 0 でも出す

        補助項目・金物手間は「数量 > 0 のみ」だが、別途計上は人が意図して
        足した行で、0 は「拾ったが 0 だった」という申告になり得る。
        黙って消すと入力そのものが消えたように見える。
        """
        mock_estimation([], additional_items=[
            {"name": "スリーブ", "quantity": 0, "unit": "ヶ所", "unit_price": 500}])
        out = await InternalBreakdownExportService.export(
            db=None, project_id=uuid4(), project_name="t")
        ws = _load_xlsx(out)["内訳書"]
        assert _find_first_row_with_value_local(ws, 2, "スリーブ") is not None

    @pytest.mark.asyncio
    async def test_missing_price_is_flagged(self, mock_estimation):
        """単価が無い行は、他セクションと同じ「単価未設定」の扱いになる

        別経路で書くと「Excel は警告するが画面は出さない」が生まれるため、
        単価マスタと同じ put_price を通していることの回帰。
        """
        mock_estimation([], additional_items=[
            {"name": "インサート", "quantity": 10, "unit": "ヶ所"}])
        out = await InternalBreakdownExportService.export(
            db=None, project_id=uuid4(), project_name="t")
        ws = _load_xlsx(out)["内訳書"]
        r = _find_first_row_with_value_local(ws, 2, "インサート")
        assert ws.cell(row=r, column=6).value is None
        assert "単価未設定" in (ws.cell(row=r, column=8).value or "")
        # 冒頭サマリにも件数が出る（合計だけ見て総額と読まれるのを防ぐ）
        assert "単価" in (ws.cell(row=SUMMARY_ROW, column=1).value or "")

    @pytest.mark.asyncio
    async def test_subtotal_sums_the_free_rows(self, mock_estimation):
        """小計は自由行の範囲を合計する"""
        mock_estimation([], additional_items=[
            {"name": "A", "quantity": 1, "unit": "式", "unit_price": 100},
            {"name": "B", "quantity": 2, "unit": "式", "unit_price": 200},
        ])
        out = await InternalBreakdownExportService.export(
            db=None, project_id=uuid4(), project_name="t")
        ws = _load_xlsx(out)["内訳書"]
        first = _find_first_row_with_value_local(ws, 2, "A")
        sub = _find_first_row_with_value_local(ws, 2, _ADD_SUBTOTAL)
        assert ws.cell(row=sub, column=7).value == f"=SUM(G{first}:G{first + 1})"

    @pytest.mark.asyncio
    async def test_subtotal_is_in_grand_total_but_not_in_area(self, mock_estimation):
        """金額の総合計には入るが、面積（m²）の合計には入らない

        単位が m / ヶ所 / 本 と混在するため（補助項目・金物手間と同じ扱い）。
        面積に足すと「1690 m²」のような契約数量が別単位の数で汚れる。
        """
        mock_estimation([{"classification": "普通型枠", "part": "基礎部",
                          "area": 10.0, "count": 1}],
                        additional_items=[
                            {"name": "A", "quantity": 1, "unit": "本", "unit_price": 100}])
        out = await InternalBreakdownExportService.export(
            db=None, project_id=uuid4(), project_name="t")
        ws = _load_xlsx(out)["内訳書"]
        sub = _find_first_row_with_value_local(ws, 2, _ADD_SUBTOTAL)
        total = _find_first_row_with_value_local(ws, 2, "合計")
        assert f"G{sub}" in (ws.cell(row=total, column=7).value or "")   # 金額には入る
        assert f"D{sub}" not in (ws.cell(row=total, column=4).value or "")  # 面積には入らない


# ============================================================
# 安全衛生経費（2026-08-12 G-3）
# ============================================================
#
# 制度上の位置づけ（一次情報で確認）: 改正後の建設業法第20条は、材料費・労務費・
# 「適正な施工を確保するために不可欠な経費」の内訳を記載した見積書を作成するよう
# **努めなければならない**（義務ではなく努力義務）と定める。
# 算出方法の簡便法は「工事金額 × 率」で、法定福利費（労務費総額 × 率）とは
# 率を掛ける相手が違う。
# 出典: 国土交通省「労務費・必要経費等を内訳明示した見積りの普及に向けて」
#       https://www.mlit.go.jp/policy/shingikai/content/001855074.pdf


class TestSafetyCost:

    @pytest.mark.asyncio
    async def test_row_is_always_present(self, mock_estimation):
        """行は常に出す（率が未入力でも）

        制度上の内訳明示の対象なので、行そのものが無いと
        「その経費を検討していない」ことすら紙から読めない。
        """
        mock_estimation([])
        out = await InternalBreakdownExportService.export(
            db=None, project_id=uuid4(), project_name="t")
        ws = _load_xlsx(out)["内訳書"]
        assert _find_first_row_with_value_local(ws, 2, "安全衛生経費") is not None

    @pytest.mark.asyncio
    async def test_basis_is_construction_amount_not_labor(self, mock_estimation):
        """率を掛ける相手は工事金額（労務費ではない）

        国の作成手順の簡便法が「工事金額×(1年間の総額÷売上高)」であるため。
        法定福利費と同じ労務費ベースにすると、制度と違う数字が出る。
        """
        mock_estimation([{"classification": "普通型枠", "part": "基礎部",
                          "area": 10.0, "count": 1}])
        out = await InternalBreakdownExportService.export(
            db=None, project_id=uuid4(), project_name="t")
        ws = _load_xlsx(out)["内訳書"]
        total_row = _find_first_row_with_value_local(ws, 2, "合計")
        r = _find_first_row_with_value_local(ws, 2, "安全衛生経費")
        assert ws.cell(row=r, column=4).value == f"=G{total_row}"   # 数量＝工事金額
        assert ws.cell(row=r, column=5).value == "円"
        assert "工事金額" in (ws.cell(row=r, column=3).value or "")

    @pytest.mark.asyncio
    async def test_rate_is_blank_with_no_default(self, mock_estimation):
        """率に既定値を書かない

        率は「1年間に店社で支出した安全衛生経費の総額 ÷ 売上高」で会社ごとの実績値。
        製品が例示値を書くと、それが正解に見えてそのまま通る。
        """
        mock_estimation([])
        out = await InternalBreakdownExportService.export(
            db=None, project_id=uuid4(), project_name="t")
        ws = _load_xlsx(out)["内訳書"]
        r = _find_first_row_with_value_local(ws, 2, "安全衛生経費")
        assert ws.cell(row=r, column=6).value is None
        # 率が空欄の間は金額を出さない（0 円で合計に入れない）
        assert ws.cell(row=r, column=7).value == f'=IF(F{r}="","",D{r}*F{r})'
        assert "未入力" in (ws.cell(row=r, column=8).value or "")

    @pytest.mark.asyncio
    async def test_shown_even_when_labor_is_blocked(self, mock_estimation):
        """労務費が出せない状態でも安全衛生経費の行は黙らせない

        工事金額は労務比率と無関係に出ているので、率さえ入れれば正しく出る。
        法定福利費の欠けに巻き込むと、直せるものまで空欄になる。
        """
        # db=None ＝ 労務比率が1件も無い＝ labor_blocked
        mock_estimation([{"classification": "普通型枠", "part": "基礎部",
                          "area": 10.0, "count": 1}])
        out = await InternalBreakdownExportService.export(
            db=None, project_id=uuid4(), project_name="t")
        ws = _load_xlsx(out)["内訳書"]
        w = _find_first_row_with_value_local(ws, 2, "法定福利費")
        r = _find_first_row_with_value_local(ws, 2, "安全衛生経費")
        # 法定福利費は空欄（労務費が出せない）
        assert ws.cell(row=w, column=7).value is None
        # 安全衛生経費は式が入っている（率を入れれば出る）
        assert ws.cell(row=r, column=7).value == f'=IF(F{r}="","",D{r}*F{r})'

    @pytest.mark.asyncio
    async def test_note_points_to_additional_items_for_itemized_case(self, mock_estimation):
        """現場ごとの積み上げは別途計上へ、と紙の上で案内する

        国の作成手順は「個別工事現場における安全衛生経費は個別に積み上げ計算」も
        認めている。率方式しか案内しないと、積み上げたい人の行き先が無い。
        """
        mock_estimation([])
        out = await InternalBreakdownExportService.export(
            db=None, project_id=uuid4(), project_name="t")
        ws = _load_xlsx(out)["内訳書"]
        r = _find_first_row_with_value_local(ws, 2, "安全衛生経費")
        assert "別途計上" in (ws.cell(row=r, column=8).value or "")


# ============================================================
# 歩掛による労務費（2026-08-12 G-3 訂正3）
# ============================================================
#
# 制度（国土交通省「労務費・必要経費等を内訳明示した見積りの普及に向けて」）は
# 労務費額を「技能者の労務の単価 × 歩掛 × 作業量」で算出することを基本とし、
# 歩掛の併記も求めている。ここで固定するのは次の3点:
#   ① 歩掛のある行は制度の式で出す（労務比率の式に落ちない）
#   ② 歩掛を入れていない案件の出力は 1 セルも変わらない（既存案件を壊さない）
#   ③ 労務単価が未設定なら金額を出さない（0 円で黙って通さない）


def _rate_row(ws) -> int | None:
    return _find_first_row_with_value(ws, 2, "労務単価")


class TestProductivityColumns:
    """歩掛の列（K: 歩掛 / L: 延べ人工）と労務費の式"""

    @pytest.mark.asyncio
    async def test_headers_have_productivity_columns(self, mock_estimation):
        """見出しに歩掛・延べ人工が出る（既存の A〜J は動かさない）"""
        mock_estimation([])
        out = await InternalBreakdownExportService.export(
            db=None, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        assert ws.cell(row=4, column=8).value == "備考", "既存の列位置が動いている"
        assert ws.cell(row=4, column=9).value == "労務比率"
        assert ws.cell(row=4, column=10).value == "うち労務費"
        assert ws.cell(row=4, column=11).value == "歩掛（人日/単位）"
        assert ws.cell(row=4, column=12).value == "延べ人工（人日）"

    @pytest.mark.asyncio
    async def test_labor_cost_uses_rate_times_man_days(
            self, mock_estimation, mock_price_map):
        """歩掛のある行は「労務単価 × 延べ人工」＝制度の式で出す

        比率の式（G×I）に落ちていないことを式そのもので固定する。
        労務単価は末尾の専用行を **絶対参照**する（紙の上で単価を変えられる）。
        """
        mock_estimation(CORE_TWO_ROWS)
        db = mock_price_map(
            {"CORE:NORMAL:FOUNDATION": 6800.0, "CORE:NORMAL:ABOVE_GROUND": 5900.0},
            productivities={"CORE:NORMAL:FOUNDATION": 0.25,
                            "CORE:NORMAL:ABOVE_GROUND": 0.2},
            labor_unit_price=24000.0)
        out = await InternalBreakdownExportService.export(
            db=db, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        rate = _rate_row(ws)
        assert rate is not None, "労務単価の行が出ていない"
        assert ws.cell(row=rate, column=6).value == 24000.0
        for r, prod in ((6, 0.25), (7, 0.2)):
            assert ws.cell(row=r, column=11).value == prod
            # 延べ人工 = 数量 × 歩掛（歩掛が空なら空欄）
            assert ws.cell(row=r, column=12).value == f'=IF(K{r}="","",D{r}*K{r})'
            # うち労務費 = 労務単価 × 延べ人工
            assert ws.cell(row=r, column=10).value == (
                f'=IF(L{r}="","",IF($F${rate}="","",$F${rate}*L{r}))')
            # 労務比率の欄は空のまま（2つの根拠を同じ行に並べない）
            assert ws.cell(row=r, column=9).value is None

    @pytest.mark.asyncio
    async def test_man_days_are_subtotaled(self, mock_estimation, mock_price_map):
        """延べ人工は小計・合計にも出る（人工が1つも無ければ空欄）"""
        mock_estimation(CORE_TWO_ROWS)
        db = mock_price_map(
            {"CORE:NORMAL:FOUNDATION": 6800.0, "CORE:NORMAL:ABOVE_GROUND": 5900.0},
            productivities={"CORE:NORMAL:FOUNDATION": 0.25,
                            "CORE:NORMAL:ABOVE_GROUND": 0.2},
            labor_unit_price=24000.0)
        out = await InternalBreakdownExportService.export(
            db=db, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        subtotal_row = _find_first_row_with_value(ws, 2, "型枠工事 小計")
        assert ws.cell(row=subtotal_row, column=12).value == (
            '=IF(COUNT(L6:L7)=0,"",SUM(L6:L7))')
        total_row = _find_first_row_with_value(ws, 2, "合計")
        assert ws.cell(row=total_row, column=12).value == (
            f'=IF(COUNT(L{subtotal_row})=0,"",SUM(L{subtotal_row}))')

    @pytest.mark.asyncio
    async def test_without_productivity_nothing_changes(
            self, mock_estimation, mock_price_map):
        """歩掛が1つも無ければ K/L は空・労務単価の行も出ない

        既存案件の内訳書が歩掛の実装で変わらないことを固定する
        （労務費の式は従来どおり金額 × 労務比率のまま）。
        """
        mock_estimation(CORE_TWO_ROWS)
        db = mock_price_map(
            {"CORE:NORMAL:FOUNDATION": 6800.0, "CORE:NORMAL:ABOVE_GROUND": 5900.0},
            {"CORE:NORMAL:FOUNDATION": 0.55, "CORE:NORMAL:ABOVE_GROUND": 0.55})
        out = await InternalBreakdownExportService.export(
            db=db, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        assert _rate_row(ws) is None, "使わない労務単価の行が紙に出ている"
        for r in (6, 7):
            assert ws.cell(row=r, column=11).value is None
            assert ws.cell(row=r, column=12).value is None
            assert ws.cell(row=r, column=10).value == f'=IF(I{r}="","",G{r}*I{r})'


class TestLaborUnitPriceUnsetIsNotSilent:
    """労務単価が未設定なら労務費を出さない（0 円で黙って通さない）"""

    @pytest.mark.asyncio
    async def test_rate_cell_is_marked_and_welfare_is_blocked(
            self, mock_estimation, mock_price_map):
        mock_estimation(CORE_TWO_ROWS)
        db = mock_price_map(
            {"CORE:NORMAL:FOUNDATION": 6800.0, "CORE:NORMAL:ABOVE_GROUND": 5900.0},
            productivities={"CORE:NORMAL:FOUNDATION": 0.25,
                            "CORE:NORMAL:ABOVE_GROUND": 0.2})
        out = await InternalBreakdownExportService.export(
            db=db, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        rate = _rate_row(ws)
        assert ws.cell(row=rate, column=6).value is None
        # 単価未設定と同じ「悪い」書式＝直すべき1セルが目で分かる
        assert ws.cell(row=rate, column=6).fill.start_color.rgb.endswith("FFC7CE")
        assert "労務単価" in (ws.cell(row=rate, column=8).value or "")

        # 労務費合計が欠けるので法定福利費は計上しない（既存の作法どおり）
        w = _find_first_row_with_value(ws, 2, "法定福利費")
        assert ws.cell(row=w, column=7).value is None
        # 直す場所は「労務比率」ではなく「労務単価」だと名指しする
        assert "労務単価" in (ws.cell(row=w, column=8).value or "")

    @pytest.mark.asyncio
    async def test_man_days_still_appear(self, mock_estimation, mock_price_map):
        """金額は止めても人工数は出す（数量と歩掛だけで決まる値）"""
        mock_estimation(CORE_TWO_ROWS)
        db = mock_price_map(
            {"CORE:NORMAL:FOUNDATION": 6800.0, "CORE:NORMAL:ABOVE_GROUND": 5900.0},
            productivities={"CORE:NORMAL:FOUNDATION": 0.25,
                            "CORE:NORMAL:ABOVE_GROUND": 0.2})
        out = await InternalBreakdownExportService.export(
            db=db, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]
        for r in (6, 7):
            assert ws.cell(row=r, column=12).value == f'=IF(K{r}="","",D{r}*K{r})'


class TestBasisIsDeclared:
    """どちらの式で労務費を出したかを紙の上で申告する"""

    @pytest.mark.asyncio
    async def test_summary_declares_the_basis(self, mock_estimation, mock_price_map):
        """冒頭サマリに「労務費の算出: 歩掛 N 行 / 労務比率 M 行」が出る"""
        mock_estimation(CORE_TWO_ROWS)
        db = mock_price_map(
            {"CORE:NORMAL:FOUNDATION": 6800.0, "CORE:NORMAL:ABOVE_GROUND": 5900.0},
            {"CORE:NORMAL:ABOVE_GROUND": 0.55},
            productivities={"CORE:NORMAL:FOUNDATION": 0.25},
            labor_unit_price=24000.0)
        out = await InternalBreakdownExportService.export(
            db=db, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        summary = ws.cell(row=SUMMARY_ROW, column=1).value or ""
        assert "労務費の算出: 歩掛 1 行" in summary
        assert "労務比率 1 行" in summary

    @pytest.mark.asyncio
    async def test_ignored_ratio_is_reported_on_the_row(
            self, mock_estimation, mock_price_map):
        """歩掛と比率が両方入っている行は、比率を使っていないことを備考に出す"""
        mock_estimation(CORE_TWO_ROWS)
        db = mock_price_map(
            {"CORE:NORMAL:FOUNDATION": 6800.0, "CORE:NORMAL:ABOVE_GROUND": 5900.0},
            {"CORE:NORMAL:FOUNDATION": 0.55},
            productivities={"CORE:NORMAL:FOUNDATION": 0.25},
            labor_unit_price=24000.0)
        out = await InternalBreakdownExportService.export(
            db=db, project_id=uuid4(), project_name="test")
        ws = _load_xlsx(out)["内訳書"]

        assert "労務比率は未使用" in (ws.cell(row=6, column=8).value or "")
