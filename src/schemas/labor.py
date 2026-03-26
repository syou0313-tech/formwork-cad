"""
労務種別マスタスキーマ (プロ仕様完全版)

労務種別マスタのPydanticモデル - 実務で必要な全項目を網羅
"""
from pydantic import BaseModel, Field, field_validator
from datetime import datetime
from typing import Optional, Dict
from decimal import Decimal


class LaborTypeBase(BaseModel):
    """労務種別マスタ基本スキーマ"""
    name: str = Field(..., min_length=1, max_length=100, description="労務種別名（型枠大工、鉄筋工など）")
    daily_wage: Decimal = Field(..., ge=0, description="日当")
    skill_level: Optional[str] = Field(None, max_length=20, description="技能レベル（熟練、普通など）")
    
    # プロ仕様拡張フィールド
    hourly_wage: Optional[Decimal] = Field(None, ge=0, description="時間単価")
    social_insurance_rate: Optional[Decimal] = Field(None, ge=0, le=100, description="社会保険料率 (%)")
    allowance_amount: Optional[Decimal] = Field(None, ge=0, description="諸手当")
    qualification: Optional[str] = Field(None, max_length=200, description="資格")
    grade: Optional[int] = Field(None, ge=1, le=5, description="等級 (1-5)")
    employment_type: Optional[str] = Field(None, max_length=20, description="雇用形態")
    regional_wage: Optional[Dict[str, float]] = Field(None, description="地域別賃金 {'tokyo': 28000, 'osaka': 25000}")
    
    @field_validator('employment_type')
    @classmethod
    def validate_employment_type(cls, v):
        if v is not None and v not in ['regular', 'temporary', 'contract', '常用', '応援', '契約']:
            raise ValueError('employment_type must be regular, temporary, or contract')
        return v
    
    @field_validator('regional_wage')
    @classmethod
    def validate_regional_wage(cls, v):
        if v is not None:
            for region, wage in v.items():
                if wage <= 0:
                    raise ValueError(f'Wage for {region} must be positive')
        return v


class LaborTypeCreate(LaborTypeBase):
    """労務種別マスタ作成スキーマ"""
    pass


class LaborTypeUpdate(BaseModel):
    """労務種別マスタ更新スキーマ"""
    name: Optional[str] = Field(None, min_length=1, max_length=100)
    daily_wage: Optional[Decimal] = Field(None, ge=0)
    skill_level: Optional[str] = Field(None, max_length=20)
    is_active: Optional[bool] = None
    
    # プロ仕様拡張フィールド
    hourly_wage: Optional[Decimal] = Field(None, ge=0)
    social_insurance_rate: Optional[Decimal] = Field(None, ge=0, le=100)
    allowance_amount: Optional[Decimal] = Field(None, ge=0)
    qualification: Optional[str] = Field(None, max_length=200)
    grade: Optional[int] = Field(None, ge=1, le=5)
    employment_type: Optional[str] = Field(None, max_length=20)
    regional_wage: Optional[Dict[str, float]] = None


class LaborTypeResponse(LaborTypeBase):
    """労務種別マスタレスポンススキーマ"""
    id: int
    is_active: bool
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True

