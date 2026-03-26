"""
原価計算エンジンの単体テスト
"""
import pytest
from decimal import Decimal
from src.services.cost_calculator import CostCalculator
from src.db.models import Material, LaborProductivity, LaborType


class TestCostCalculator:
    """CostCalculatorクラスのテスト"""
    
    def test_calculate_material_cost_basic(self):
        """材料費計算 - 基本"""
        calc = CostCalculator()
        
        # モックマテリアル
        material = Material(
            id=1,
            name="合板",
            unit_price=Decimal('1000'),
            unit="枚",
            loss_rate=Decimal('5'),  # 5%
            reuse_count=Decimal('3')  # 3回転用
        )
        
        quantity = Decimal('100')  # 100枚
        
        result = calc.calculate_material_cost(material, quantity)
        
        # 期待値: 1000 × 100 × (1 + 0.05) / 3 = 35,000
        expected = Decimal('35000.00')
        
        assert result == expected
    
    def test_calculate_material_cost_no_loss(self):
        """材料費計算 - ロス率0%"""
        calc = CostCalculator()
        
        material = Material(
            id=1,
            name="鋼管",
            unit_price=Decimal('500'),
            unit="本",
            loss_rate=Decimal('0'),
            reuse_count=Decimal('1')
        )
        
        quantity = Decimal('50')
        
        result = calc.calculate_material_cost(material, quantity)
        
        # 期待値: 500 × 50 × 1 / 1 = 25,000
        expected = Decimal('25000.00')
        
        assert result == expected
    
    def test_calculate_material_cost_high_reuse(self):
        """材料費計算 - 高転用回数"""
        calc = CostCalculator()
        
        material = Material(
            id=1,
            name="鋼製型枠",
            unit_price=Decimal('10000'),
            unit="m²",
            loss_rate=Decimal('2'),
            reuse_count=Decimal('10')  # 10回転用
        )
        
        quantity = Decimal('20')
        
        result = calc.calculate_material_cost(material, quantity)
        
        # 期待値: 10000 × 20 × 1.02 / 10 = 20,400
        expected = Decimal('20400.00')
        
        assert result == expected
    
    def test_calculate_labor_cost_basic(self, db_session):
        """労務費計算 - 基本"""
        calc = CostCalculator()
        
        # モックデータ
        productivity = LaborProductivity(
            id=1,
            productivity=Decimal('0.20'),  # 0.20人工/m²
            formwork_type_id=1,
            labor_type_id=1
        )
        
        labor_type = LaborType(
            id=1,
            name="型枠大工",
            daily_wage=Decimal('25000'),  # 25,000円/日
            allowance_rate=Decimal('10'),  # 諸手当10%
            insurance_rate=Decimal('13')  # 社会保険13%
        )
        
        area = Decimal('100')  # 100m²
        conditions = {}
        
        result = calc.calculate_labor_cost(
            area, productivity, labor_type, conditions
        )
        
        # 人工数: 100 × 0.20 = 20人工
        # 実質日額: 25000 × (1 + 0.10 + 0.13) = 30,750円
        # 労務費: 20 × 30,750 = 615,000円
        
        assert result['man_days'] == Decimal('20.00')
        assert result['actual_daily_wage'] == Decimal('30750.00')
        assert result['labor_cost'] == Decimal('615000.00')
    
    def test_calculate_labor_cost_with_adjustment(self, db_session):
        """労務費計算 - 補正あり"""
        calc = CostCalculator()
        
        productivity = LaborProductivity(
            id=1,
            productivity=Decimal('0.20'),
            formwork_type_id=1,
            labor_type_id=1
        )
        
        labor_type = LaborType(
            id=1,
            name="型枠大工",
            daily_wage=Decimal('25000'),
            allowance_rate=Decimal('10'),
            insurance_rate=Decimal('13')
        )
        
        area = Decimal('100')
        conditions = {
            'is_high_place': True,
            'height_meters': 8  # 高所8m → 1.3倍
        }
        
        result = calc.calculate_labor_cost(
            area, productivity, labor_type, conditions
        )
        
        # 補正後歩掛: 0.20 × 1.3 = 0.26
        # 人工数: 100 × 0.26 = 26人工
        # 労務費: 26 × 30,750 = 799,500円
        
        assert result['adjusted_productivity'] == Decimal('0.2600')
        assert result['man_days'] == Decimal('26.00')
        assert result['labor_cost'] == Decimal('799500.00')
    
    def test_calculate_total_cost(self):
        """総原価計算"""
        calc = CostCalculator()
        
        material_cost = Decimal('1000000')  # 100万円
        labor_cost = Decimal('500000')  # 50万円
        overhead_rate = Decimal('10')  # 10%
        
        result = calc.calculate_total_cost(
            material_cost, labor_cost, overhead_rate
        )
        
        # 諸経費: (1,000,000 + 500,000) × 0.10 = 150,000
        # 総原価: 1,000,000 + 500,000 + 150,000 = 1,650,000
        
        assert result['overhead_cost'] == Decimal('150000.00')
        assert result['total_cost'] == Decimal('1650000.00')


@pytest.fixture
def db_session():
    """テスト用DBセッション"""
    # 実際の実装ではテスト用DBを使用
    return None
