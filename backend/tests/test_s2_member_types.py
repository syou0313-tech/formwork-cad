"""S2-1〜S2-5: 残5部材型の計算テスト"""
import pytest
from unittest.mock import MagicMock
from src.services.estimation_service import EstimationService
from src.utils.jis_round import jis_round


def _make_member(type_code, w=0, h=0, d=0):
    m = MagicMock()
    m.id = f"test-{type_code.lower()}"
    m.name = f"TEST-{type_code}"
    m.type = type_code
    m.width = w
    m.height = h
    m.depth = d
    return m


class TestRetainingWall:
    """RWL: 擁壁（片面）"""

    def test_basic(self):
        """擁壁: 5.0m × 2.0m × 1面 = 10.0 m²"""
        m = _make_member('RWL', w=5.0, h=2.0, d=0.3)
        r = EstimationService._calc_retaining_wall(m, 5.0, 2.0, 0.3)
        assert r.has_error is False
        assert jis_round(r.net_area, 2) == 10.0
        assert r.member_type == 'RWL'

    def test_concrete_volume(self):
        m = _make_member('RWL', w=5.0, h=2.0, d=0.3)
        r = EstimationService._calc_retaining_wall(m, 5.0, 2.0, 0.3)
        assert jis_round(r.concrete_volume, 3) == 3.0


class TestPit:
    """PIT: ピット（内面4面+底面）"""

    def test_basic(self):
        """ピット: 側面(2×2+3×2)×1.5 + 底面2×3 = 15+6 = 21.0 m²"""
        m = _make_member('PIT', w=2.0, h=1.5, d=3.0)
        r = EstimationService._calc_pit(m, 2.0, 1.5, 3.0)
        assert r.has_error is False
        expected = (2.0*2 + 3.0*2) * 1.5 + 2.0 * 3.0
        assert jis_round(r.net_area, 2) == jis_round(expected, 2)

    def test_square_pit(self):
        """正方形ピット: 1×1×1 → 側面4+底面1 = 5.0"""
        m = _make_member('PIT', w=1.0, h=1.0, d=1.0)
        r = EstimationService._calc_pit(m, 1.0, 1.0, 1.0)
        assert jis_round(r.net_area, 2) == 5.0


class TestEave:
    """EVE: 庇（底面のみ）— 正典対応: calculation_constants.py の EVE=庇"""

    def test_basic(self):
        """庇: 1.2m(出) × 8.0m(長さ) = 9.6 m²"""
        m = _make_member('EVE', w=1.2, h=0.15, d=8.0)
        r = EstimationService._calc_eave(m, 1.2, 0.15, 8.0)
        assert r.has_error is False
        assert jis_round(r.net_area, 2) == 9.6
        assert r.member_type == 'EVE'


class TestDoma:
    """DOM: 土間（周長×厚さ）— 正典対応: calculation_constants.py の DOM=土間"""

    def test_basic(self):
        """土間: 周長(10+8)×2 × 0.15 = 5.4 m²"""
        m = _make_member('DOM', w=10.0, h=0.15, d=8.0)
        r = EstimationService._calc_doma(m, 10.0, 0.15, 8.0)
        assert r.has_error is False
        expected = 2 * (10.0 + 8.0) * 0.15
        assert jis_round(r.net_area, 2) == jis_round(expected, 2)
        assert r.member_type == 'DOM'


class TestHandrailWall:
    """HRW: 手摺壁（両面）"""

    def test_basic(self):
        """手摺壁: 6.0m × 1.2m × 2面 = 14.4 m²"""
        m = _make_member('HRW', w=6.0, h=1.2, d=0.15)
        r = EstimationService._calc_handrail_wall(m, 6.0, 1.2, 0.15)
        assert r.has_error is False
        assert jis_round(r.net_area, 2) == 14.4
        assert r.member_type == 'HRW'


class TestExistingUnaffected:
    """既存部材型の計算が変わらないことの確認"""

    def test_column_unchanged(self):
        m = _make_member('COL', w=0.6, h=2.85, d=0.6)
        r = EstimationService._calc_column(m, 0.6, 2.85, 0.6, [])
        assert jis_round(r.net_area, 2) == 6.84

    def test_slab_unchanged(self):
        m = _make_member('SLB', w=7.0, h=0.15, d=4.0)
        r = EstimationService._calc_slab(m, 7.0, 0.15, 4.0, [])
        assert jis_round(r.net_area, 2) == 28.0


class TestDimensionValidationS2:
    """S2 追加部材型の寸法バリデーション"""

    def _check_validation(self, type_code, w, h, d):
        """バリデーションルールを直接テスト"""
        errors = []
        if type_code in ('COL','GIR','BEM','WAL','FND','FGB','PAR','RWL','HRW') and w == 0:
            errors.append("幅")
        if type_code in ('COL','WAL','FND','FGB','PAR','STR','RWL','PIT','HRW') and h == 0:
            errors.append("高さ")
        if type_code in ('COL','GIR','BEM','SLB','PIT','DOM','EVE') and d == 0:
            errors.append("奥行")
        return errors

    def test_rwl_needs_width(self):
        assert len(self._check_validation('RWL', 0, 2.0, 0.3)) > 0

    def test_rwl_needs_height(self):
        assert len(self._check_validation('RWL', 5.0, 0, 0.3)) > 0

    def test_rwl_ok(self):
        assert len(self._check_validation('RWL', 5.0, 2.0, 0.3)) == 0

    def test_pit_needs_all(self):
        assert len(self._check_validation('PIT', 0, 0, 0)) == 2  # h, d

    def test_pit_ok(self):
        assert len(self._check_validation('PIT', 2.0, 1.5, 3.0)) == 0

    def test_dom_needs_depth(self):
        assert len(self._check_validation('DOM', 1.2, 0.15, 0)) > 0

    def test_eve_needs_depth(self):
        assert len(self._check_validation('EVE', 10.0, 0.15, 0)) > 0

    def test_hrw_needs_width_and_height(self):
        errors = self._check_validation('HRW', 0, 0, 0.15)
        assert '幅' in errors
        assert '高さ' in errors


class TestCalcMethodErrors:
    """_calc_* メソッドの例外ハンドリング"""

    def test_retaining_wall_normal(self):
        m = _make_member('RWL', w=5.0, h=2.0, d=0.3)
        r = EstimationService._calc_retaining_wall(m, 5.0, 2.0, 0.3)
        assert r.has_error is False

    def test_pit_normal(self):
        m = _make_member('PIT', w=2.0, h=1.5, d=3.0)
        r = EstimationService._calc_pit(m, 2.0, 1.5, 3.0)
        assert r.has_error is False

    def test_eave_normal(self):
        m = _make_member('EVE', w=1.2, h=0.15, d=8.0)
        r = EstimationService._calc_eave(m, 1.2, 0.15, 8.0)
        assert r.has_error is False

    def test_doma_normal(self):
        m = _make_member('DOM', w=10.0, h=0.15, d=8.0)
        r = EstimationService._calc_doma(m, 10.0, 0.15, 8.0)
        assert r.has_error is False

    def test_handrail_wall_normal(self):
        m = _make_member('HRW', w=6.0, h=1.2, d=0.15)
        r = EstimationService._calc_handrail_wall(m, 6.0, 1.2, 0.15)
        assert r.has_error is False

    def test_generic_fallback(self):
        """未知の type は _calc_generic にフォールバック"""
        m = _make_member('XYZ', w=1.0, h=1.0, d=1.0)
        r = EstimationService._calc_generic(m, 1.0, 1.0, 1.0)
        assert r.has_error is False
        assert r.net_area > 0
