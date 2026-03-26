"""
補正計算エンジンの単体テスト
"""
import pytest
from decimal import Decimal
from src.services.productivity_calculator import ProductivityCalculator


class TestProductivityCalculator:
    """ProductivityCalculatorのテストクラス"""
    
    def test_no_conditions(self):
        """条件なしの場合、補正なし"""
        calc = ProductivityCalculator()
        result = calc.calculate_adjusted_productivity(
            Decimal('0.20'),
            {}
        )
        assert result == Decimal('0.2000')
    
    def test_high_place_over_10m(self):
        """高所作業(10m超) - 1.5倍補正"""
        calc = ProductivityCalculator()
        result = calc.calculate_adjusted_productivity(
            Decimal('0.20'),
            {'is_high_place': True, 'height_meters': 12}
        )
        # 0.20 × 1.5 = 0.30
        assert result == Decimal('0.3000')
    
    def test_high_place_5_to_10m(self):
        """高所作業(5-10m) - 1.3倍補正"""
        calc = ProductivityCalculator()
        result = calc.calculate_adjusted_productivity(
            Decimal('0.20'),
            {'is_high_place': True, 'height_meters': 8}
        )
        # 0.20 × 1.3 = 0.26
        assert result == Decimal('0.2600')
    
    def test_high_place_2_to_5m(self):
        """高所作業(2-5m) - 1.2倍補正"""
        calc = ProductivityCalculator()
        result = calc.calculate_adjusted_productivity(
            Decimal('0.20'),
            {'is_high_place': True, 'height_meters': 3}
        )
        # 0.20 × 1.2 = 0.24
        assert result == Decimal('0.2400')
    
    def test_narrow_space(self):
        """狭小空間 - 1.3倍補正"""
        calc = ProductivityCalculator()
        result = calc.calculate_adjusted_productivity(
            Decimal('0.20'),
            {'is_narrow_space': True}
        )
        # 0.20 × 1.3 = 0.26
        assert result == Decimal('0.2600')
    
    def test_winter(self):
        """冬季 - 1.1倍補正"""
        calc = ProductivityCalculator()
        result = calc.calculate_adjusted_productivity(
            Decimal('0.20'),
            {'is_winter': True}
        )
        # 0.20 × 1.1 = 0.22
        assert result == Decimal('0.2200')
    
    def test_multiple_conditions(self):
        """複数条件 - 係数の積"""
        calc = ProductivityCalculator()
        result = calc.calculate_adjusted_productivity(
            Decimal('0.20'),
            {
                'is_high_place': True,
                'height_meters': 8,
                'is_narrow_space': True,
                'is_winter': True
            }
        )
        # 0.20 × 1.3 × 1.3 × 1.1 = 0.3718
        assert result == Decimal('0.3718')
    
    def test_custom_factor(self):
        """カスタム補正係数"""
        calc = ProductivityCalculator()
        result = calc.calculate_adjusted_productivity(
            Decimal('0.20'),
            {'custom_factor': 1.25}
        )
        # 0.20 × 1.25 = 0.25
        assert result == Decimal('0.2500')
    
    def test_invalid_base_productivity(self):
        """負の基準歩掛はエラー"""
        calc = ProductivityCalculator()
        with pytest.raises(ValueError, match="must be positive"):
            calc.calculate_adjusted_productivity(Decimal('-0.20'), {})
    
    def test_invalid_custom_factor(self):
        """負のカスタム係数はエラー"""
        calc = ProductivityCalculator()
        with pytest.raises(ValueError, match="must be positive"):
            calc.calculate_adjusted_productivity(
                Decimal('0.20'),
                {'custom_factor': -1.5}
            )
    
    def test_validate_productivity_range_within(self):
        """範囲内の歩掛"""
        calc = ProductivityCalculator()
        result = calc.validate_productivity_range(
            Decimal('0.25'),
            min_value=Decimal('0.10'),
            max_value=Decimal('0.50')
        )
        assert result is True
    
    def test_validate_productivity_range_below_min(self):
        """最小値を下回る歩掛"""
        calc = ProductivityCalculator()
        result = calc.validate_productivity_range(
            Decimal('0.05'),
            min_value=Decimal('0.10'),
            max_value=Decimal('0.50')
        )
        assert result is False
    
    def test_validate_productivity_range_above_max(self):
        """最大値を上回る歩掛"""
        calc = ProductivityCalculator()
        result = calc.validate_productivity_range(
            Decimal('0.60'),
            min_value=Decimal('0.10'),
            max_value=Decimal('0.50')
        )
        assert result is False
    
    def test_validate_productivity_range_invalid_range(self):
        """min > max はエラー"""
        calc = ProductivityCalculator()
        with pytest.raises(ValueError, match="must be <="):
            calc.validate_productivity_range(
                Decimal('0.25'),
                min_value=Decimal('0.50'),
                max_value=Decimal('0.10')
            )
    
    def test_calculate_man_days(self):
        """人工数計算"""
        calc = ProductivityCalculator()
        result = calc.calculate_man_days(
            Decimal('100'),
            Decimal('0.25')
        )
        # 100 × 0.25 = 25.00
        assert result == Decimal('25.00')
    
    def test_calculate_man_days_invalid_area(self):
        """負の面積はエラー"""
        calc = ProductivityCalculator()
        with pytest.raises(ValueError, match="must be non-negative"):
            calc.calculate_man_days(Decimal('-100'), Decimal('0.25'))
    
    def test_calculate_man_days_invalid_productivity(self):
        """負の歩掛はエラー"""
        calc = ProductivityCalculator()
        with pytest.raises(ValueError, match="must be positive"):
            calc.calculate_man_days(Decimal('100'), Decimal('-0.25'))
