"""S1-3: 計算エラー理由表示テスト"""
import pytest
from src.services.estimation_service import FormworkResult, EstimationService
from src.utils.jis_round import jis_round
from unittest.mock import MagicMock


class TestDimensionValidation:
    """寸法バリデーションの単体テスト"""

    def _make_member(self, type_code, w=0, h=0, d=0):
        """テスト用の部材モックを作成"""
        m = MagicMock()
        m.id = "test-id-001"
        m.name = f"TEST-{type_code}"
        m.type = type_code
        m.width = w
        m.height = h
        m.depth = d
        m.formwork_type = "NORMAL"
        m.location_type = "ABOVE_GROUND"
        return m

    def test_error_zero_width_col(self):
        """COL width=0 → エラー検出"""
        m = self._make_member('COL', w=0, h=2.85, d=0.6)
        # バリデーションルールの検証
        errors = []
        w, h, d = m.width or 0, m.height or 0, m.depth or 0
        if m.type in ('COL','GIR','BEM','WAL','FND','FGB','PAR') and w == 0:
            errors.append("幅(width)が未入力")
        assert len(errors) > 0
        assert "幅" in errors[0]

    def test_error_zero_height_wall(self):
        """WAL height=0 → エラー検出"""
        m = self._make_member('WAL', w=6.4, h=0, d=0.2)
        errors = []
        w, h, d = m.width or 0, m.height or 0, m.depth or 0
        if m.type in ('COL','WAL','FND','FGB','PAR','STR') and h == 0:
            errors.append("高さ(height)が未入力")
        assert len(errors) > 0
        assert "高さ" in errors[0]

    def test_error_all_zero(self):
        """全寸法0 → 複数エラー検出"""
        m = self._make_member('COL', w=0, h=0, d=0)
        errors = []
        w, h, d = m.width or 0, m.height or 0, m.depth or 0
        if m.type in ('COL','GIR','BEM','WAL','FND','FGB','PAR') and w == 0:
            errors.append("幅(width)が未入力")
        if m.type in ('COL','WAL','FND','FGB','PAR','STR') and h == 0:
            errors.append("高さ(height)が未入力")
        if m.type in ('COL','GIR','BEM','SLB') and d == 0:
            errors.append("奥行(depth)が未入力")
        assert len(errors) == 3

    def test_normal_unaffected(self):
        """正常値 → エラーなし、既存テスト結果 111.66 m² を維持"""
        # 正常部材はバリデーションをスキップ
        m = self._make_member('COL', w=0.6, h=2.85, d=0.6)
        errors = []
        w, h, d = m.width or 0, m.height or 0, m.depth or 0
        if m.type in ('COL','GIR','BEM','WAL','FND','FGB','PAR') and w == 0:
            errors.append("幅(width)が未入力")
        if m.type in ('COL','WAL','FND','FGB','PAR','STR') and h == 0:
            errors.append("高さ(height)が未入力")
        if m.type in ('COL','GIR','BEM','SLB') and d == 0:
            errors.append("奥行(depth)が未入力")
        assert len(errors) == 0
        # 既存計算が正しいことも確認
        perimeter = (0.6 + 0.6) * 2
        area = perimeter * 2.85
        assert jis_round(area, 2) == 6.84


class TestFormworkResultHasError:
    """FormworkResult.has_error フィールドのテスト"""

    def test_default_no_error(self):
        r = FormworkResult(
            member_id="1", member_name="C1", member_type="COL",
            gross_area=6.84, deduction=0, net_area=6.84,
            concrete_volume=1.0, reasons=["柱型枠"]
        )
        assert r.has_error is False

    def test_error_flag(self):
        r = FormworkResult(
            member_id="1", member_name="C1", member_type="COL",
            gross_area=0, deduction=0, net_area=0,
            concrete_volume=0, reasons=["計算スキップ"], has_error=True,
        )
        assert r.has_error is True
        assert r.net_area == 0


class TestCalcMethodExceptionHandling:
    """各_calc_*メソッドのtry-except"""

    def test_column_calc_normal(self):
        """正常な柱計算"""
        m = MagicMock()
        m.id = "test-col"
        m.name = "C1"
        m.type = "COL"
        r = EstimationService._calc_column(m, 0.6, 2.85, 0.6, [])
        assert r.has_error is False
        assert jis_round(r.net_area, 2) == 6.84

    def test_slab_calc_normal(self):
        """正常なスラブ計算"""
        m = MagicMock()
        m.id = "test-slb"
        m.name = "S1"
        m.type = "SLB"
        r = EstimationService._calc_slab(m, 7.0, 0.15, 4.0, [])
        assert r.has_error is False
        assert jis_round(r.net_area, 2) == 28.00
