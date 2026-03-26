"""
原価計算エンジン

材料費・労務費の正確な計算を行う
"""
from decimal import Decimal
from typing import Optional, Dict, Any
import logging
from src.db.models import Material, LaborType, LaborProductivity
from src.services.productivity_calculator import ProductivityCalculator

logger = logging.getLogger(__name__)


class CostCalculator:
    """原価計算エンジン"""
    
    def __init__(self):
        """初期化"""
        self.logger = logger
        self.productivity_calc = ProductivityCalculator()
    
    def calculate_material_cost(
        self,
        material: Material,
        quantity: Decimal
    ) -> Dict[str, Decimal]:
        """
        材料費を計算
        
        計算式:
            基本費用 = 単価 × 数量
            ロス考慮 = 基本費用 × (1 + ロス率/100)
            実質費用 = ロス考慮 ÷ 転用回数
        
        Args:
            material: 材料マスタ
            quantity: 数量
        
        Returns:
            {
                'base_cost': 基本費用,
                'loss_amount': ロス金額,
                'cost_with_loss': ロス考慮後費用,
                'actual_cost': 実質費用 (転用考慮後),
                'unit_price': 単価,
                'quantity': 数量,
                'loss_rate': ロス率,
                'reuse_count': 転用回数
            }
        """
        if quantity < 0:
            raise ValueError(f"quantity must be non-negative, got {quantity}")
        
        # 基本費用
        base_cost = material.unit_price * quantity
        
        # ロス率適用
        loss_rate = material.loss_rate or Decimal('0')
        loss_amount = base_cost * (loss_rate / 100)
        cost_with_loss = base_cost + loss_amount
        
        # 転用回数で割る
        reuse_count = material.reuse_count or 1
        actual_cost = cost_with_loss / reuse_count
        
        result = {
            'base_cost': base_cost.quantize(Decimal('0.01')),
            'loss_amount': loss_amount.quantize(Decimal('0.01')),
            'cost_with_loss': cost_with_loss.quantize(Decimal('0.01')),
            'actual_cost': actual_cost.quantize(Decimal('0.01')),
            'unit_price': material.unit_price,
            'quantity': quantity,
            'loss_rate': loss_rate,
            'reuse_count': reuse_count
        }
        
        self.logger.info(
            f"材料費計算: {material.name} "
            f"{quantity}{material.unit} × {material.unit_price}円 "
            f"= {actual_cost}円 (ロス率{loss_rate}%, 転用{reuse_count}回)"
        )
        
        return result
    
    def calculate_labor_cost(
        self,
        area: Decimal,
        productivity: LaborProductivity,
        labor_type: LaborType,
        conditions: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Decimal]:
        """
        労務費を計算
        
        計算式:
            補正後歩掛 = 基準歩掛 × 補正係数
            人工数 = 面積 × 補正後歩掛
            実質日額 = 日額 + 諸手当 + (日額 × 社会保険料率/100)
            労務費 = 人工数 × 実質日額
        
        Args:
            area: 面積 (m²)
            productivity: 歩掛マスタ
            labor_type: 労務種別マスタ
            conditions: 作業条件 (高所、狭小、冬季など)
        
        Returns:
            {
                'man_days': 人工数,
                'base_productivity': 基準歩掛,
                'adjusted_productivity': 補正後歩掛,
                'daily_wage': 日額,
                'actual_daily_wage': 実質日額,
                'labor_cost': 労務費,
                'area': 面積
            }
        """
        if area < 0:
            raise ValueError(f"area must be non-negative, got {area}")
        
        if conditions is None:
            conditions = {}
        
        # 基準歩掛
        base_prod = productivity.base_productivity or productivity.productivity
        
        # 補正後歩掛
        adjusted_prod = self.productivity_calc.calculate_adjusted_productivity(
            base_prod,
            conditions
        )
        
        # 人工数
        man_days = area * adjusted_prod
        
        # 実質日額
        daily_wage = labor_type.daily_wage
        actual_daily_wage = daily_wage
        
        # 諸手当
        if labor_type.allowance_amount:
            actual_daily_wage += labor_type.allowance_amount
        
        # 社会保険料
        if labor_type.social_insurance_rate:
            insurance = daily_wage * (labor_type.social_insurance_rate / 100)
            actual_daily_wage += insurance
        
        # 労務費
        labor_cost = man_days * actual_daily_wage
        
        result = {
            'man_days': man_days.quantize(Decimal('0.01')),
            'base_productivity': base_prod,
            'adjusted_productivity': adjusted_prod,
            'daily_wage': daily_wage,
            'actual_daily_wage': actual_daily_wage.quantize(Decimal('0.01')),
            'labor_cost': labor_cost.quantize(Decimal('0.01')),
            'area': area
        }
        
        self.logger.info(
            f"労務費計算: {labor_type.name} "
            f"{area}m² × {adjusted_prod}人工/m² × {actual_daily_wage}円 "
            f"= {labor_cost}円"
        )
        
        return result
    
    def calculate_total_cost(
        self,
        material_costs: list,
        labor_costs: list,
        overhead_rate: Optional[Decimal] = None
    ) -> Dict[str, Decimal]:
        """
        総原価を計算
        
        Args:
            material_costs: 材料費リスト
            labor_costs: 労務費リスト
            overhead_rate: 諸経費率 (%)
        
        Returns:
            {
                'material_total': 材料費合計,
                'labor_total': 労務費合計,
                'direct_cost': 直接費,
                'overhead': 諸経費,
                'total_cost': 総原価
            }
        """
        # 材料費合計
        material_total = sum(
            cost['actual_cost'] for cost in material_costs
        )
        
        # 労務費合計
        labor_total = sum(
            cost['labor_cost'] for cost in labor_costs
        )
        
        # 直接費
        direct_cost = material_total + labor_total
        
        # 諸経費
        overhead = Decimal('0')
        if overhead_rate:
            overhead = direct_cost * (overhead_rate / 100)
        
        # 総原価
        total_cost = direct_cost + overhead
        
        return {
            'material_total': material_total.quantize(Decimal('0.01')),
            'labor_total': labor_total.quantize(Decimal('0.01')),
            'direct_cost': direct_cost.quantize(Decimal('0.01')),
            'overhead': overhead.quantize(Decimal('0.01')),
            'total_cost': total_cost.quantize(Decimal('0.01'))
        }
