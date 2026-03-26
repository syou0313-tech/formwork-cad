"""
補正計算リクエスト/レスポンススキーマ (新規)
"""
from pydantic import BaseModel, Field
from decimal import Decimal
from typing import Optional, Dict, Any


class ProductivityCalculationRequest(BaseModel):
    """補正計算リクエスト"""
    base_productivity: Decimal = Field(..., gt=0, description="基準歩掛 (人工/m²)")
    is_high_place: Optional[bool] = Field(default=False, description="高所作業")
    height_meters: Optional[float] = Field(default=0, description="作業高さ (m)")
    is_narrow_space: Optional[bool] = Field(default=False, description="狭小空間")
    is_winter: Optional[bool] = Field(default=False, description="冬季 (11月-3月)")
    custom_factor: Optional[float] = Field(default=None, description="カスタム補正係数")
    
    class Config:
        json_schema_extra = {
            "example": {
                "base_productivity": 0.20,
                "is_high_place": True,
                "height_meters": 8,
                "is_narrow_space": True,
                "is_winter": False
            }
        }


class ProductivityCalculationResponse(BaseModel):
    """補正計算レスポンス"""
    base_productivity: Decimal = Field(..., description="基準歩掛")
    adjusted_productivity: Decimal = Field(..., description="補正後歩掛")
    applied_factors: Dict[str, Decimal] = Field(..., description="適用された補正係数")
    conditions: Dict[str, Any] = Field(..., description="作業条件")
    
    class Config:
        json_schema_extra = {
            "example": {
                "base_productivity": 0.20,
                "adjusted_productivity": 0.3718,
                "applied_factors": {
                    "height_factor": 1.3,
                    "narrow_space_factor": 1.3,
                    "winter_factor": 1.1
                },
                "conditions": {
                    "is_high_place": True,
                    "height_meters": 8,
                    "is_narrow_space": True,
                    "is_winter": True
                }
            }
        }


class LaborCostCalculationRequest(BaseModel):
    """労務費計算リクエスト"""
    area: Decimal = Field(..., ge=0, description="面積 (m²)")
    productivity_id: int = Field(..., description="歩掛マスタID")
    labor_type_id: int = Field(..., description="労務種別ID")
    is_high_place: Optional[bool] = Field(default=False, description="高所作業")
    height_meters: Optional[float] = Field(default=0, description="作業高さ (m)")
    is_narrow_space: Optional[bool] = Field(default=False, description="狭小空間")
    is_winter: Optional[bool] = Field(default=False, description="冬季")
    
    class Config:
        json_schema_extra = {
            "example": {
                "area": 100,
                "productivity_id": 1,
                "labor_type_id": 1,
                "is_high_place": True,
                "height_meters": 8
            }
        }


class LaborCostCalculationResponse(BaseModel):
    """労務費計算レスポンス"""
    area: Decimal
    man_days: Decimal = Field(..., description="人工数")
    base_productivity: Decimal = Field(..., description="基準歩掛")
    adjusted_productivity: Decimal = Field(..., description="補正後歩掛")
    daily_wage: Decimal = Field(..., description="日額")
    actual_daily_wage: Decimal = Field(..., description="実質日額 (諸手当・保険料込)")
    labor_cost: Decimal = Field(..., description="労務費")
    labor_type_name: str = Field(..., description="労務種別名")
    
    class Config:
        json_schema_extra = {
            "example": {
                "area": 100,
                "man_days": 37.18,
                "base_productivity": 0.20,
                "adjusted_productivity": 0.3718,
                "daily_wage": 25000,
                "actual_daily_wage": 30750,
                "labor_cost": 1143465,
                "labor_type_name": "型枠大工"
            }
        }
