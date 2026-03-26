"""
積算計算スキーマ

積算計算に関するPydanticモデル
"""
from pydantic import BaseModel, Field
from decimal import Decimal
from typing import Optional, Dict, Any


class CostBreakdown(BaseModel):
    """原価内訳"""
    material_cost: Decimal = Field(..., description="材料費")
    labor_cost: Decimal = Field(..., description="労務費")
    overhead_cost: Decimal = Field(..., description="諸経費")
    subtotal: Decimal = Field(..., description="小計")
    tax_amount: Decimal = Field(..., description="消費税額")
    total_amount: Decimal = Field(..., description="合計金額")


class TaxCalculation(BaseModel):
    """消費税計算"""
    tax_rate: Decimal = Field(..., description="消費税率(%)")
    taxable_amount: Decimal = Field(..., description="課税対象額")
    tax_amount: Decimal = Field(..., description="消費税額")
    total_with_tax: Decimal = Field(..., description="税込合計")


class CalculationRequest(BaseModel):
    """計算リクエスト"""
    estimation_id: int = Field(..., description="積算データID")
    tax_rate: Optional[Decimal] = Field(None, description="消費税率(%)")
    overhead_rate: Optional[Decimal] = Field(None, description="諸経費率(%)")


class CalculationResult(BaseModel):
    """計算結果"""
    estimation_id: int = Field(..., description="積算データID")
    cost_breakdown: CostBreakdown = Field(..., description="原価内訳")
    tax_calculation: TaxCalculation = Field(..., description="消費税計算")
    message: str = Field(..., description="メッセージ")
    
    class Config:
        from_attributes = True


# 型枠工事専用: 補正計算スキーマ
class ProductivityCalculationRequest(BaseModel):
    """歩掛補正計算リクエスト"""
    base_productivity: Decimal = Field(..., description="基準歩掛(人工/m²)")
    is_high_place: bool = Field(False, description="高所作業")
    height_meters: Optional[Decimal] = Field(None, description="高さ(m)")
    is_narrow_space: bool = Field(False, description="狭小空間")
    is_winter: bool = Field(False, description="冬季施工")
    custom_factor: Optional[Decimal] = Field(None, description="カスタム補正係数")


class ProductivityCalculationResponse(BaseModel):
    """歩掛補正計算レスポンス"""
    base_productivity: Decimal = Field(..., description="基準歩掛")
    adjusted_productivity: Decimal = Field(..., description="補正後歩掛")
    applied_factors: Dict[str, Decimal] = Field(..., description="適用された補正係数")
    conditions: Dict[str, Any] = Field(..., description="作業条件")


class LaborCostCalculationRequest(BaseModel):
    """労務費計算リクエスト"""
    area: Decimal = Field(..., description="面積(m²)")
    productivity_id: int = Field(..., description="歩掛マスタID")
    labor_type_id: int = Field(..., description="労務種別ID")
    is_high_place: bool = Field(False, description="高所作業")
    height_meters: Optional[Decimal] = Field(None, description="高さ(m)")
    is_narrow_space: bool = Field(False, description="狭小空間")
    is_winter: bool = Field(False, description="冬季施工")


class LaborCostCalculationResponse(BaseModel):
    """労務費計算レスポンス"""
    area: Decimal = Field(..., description="面積(m²)")
    man_days: Decimal = Field(..., description="所要人工")
    base_productivity: Decimal = Field(..., description="基準歩掛")
    adjusted_productivity: Decimal = Field(..., description="補正後歩掛")
    daily_wage: Decimal = Field(..., description="基準日額")
    actual_daily_wage: Decimal = Field(..., description="実際の日額")
    labor_cost: Decimal = Field(..., description="労務費")
    labor_type_name: str = Field(..., description="労務種別名")
