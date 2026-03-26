"""
材料マスタスキーマ (プロ仕様完全版)

材料マスタのPydanticモデル - 実務で必要な全項目を網羅
"""
from pydantic import BaseModel, Field, field_validator
from datetime import datetime
from typing import Optional, Dict
from decimal import Decimal


class MaterialBase(BaseModel):
    """材料マスタ基本スキーマ"""
    name: str = Field(..., min_length=1, max_length=200, description="材料名")
    category: str = Field(..., min_length=1, max_length=50, description="カテゴリ（コンクリート、型枠材、鉄筋など）")
    specification: Optional[str] = Field(None, max_length=200, description="規格・仕様")
    unit: str = Field(..., min_length=1, max_length=20, description="単位（m3, m2, kg など）")
    unit_price: Decimal = Field(..., ge=0, description="単価")
    reuse_count: int = Field(default=1, ge=1, le=100, description="転用回数")
    stock_quantity: Decimal = Field(default=Decimal('0.0'), ge=0, description="在庫数")
    
    # プロ仕様拡張フィールド
    loss_rate: Optional[Decimal] = Field(None, ge=0, le=100, description="ロス率 (%)")
    rental_purchase_type: Optional[str] = Field(None, max_length=20, description="レンタル/購入区分")
    min_order_unit: Optional[Decimal] = Field(None, gt=0, description="最小発注単位")
    supplier_name: Optional[str] = Field(None, max_length=200, description="仕入先名")
    supplier_code: Optional[str] = Field(None, max_length=50, description="仕入先コード")
    weight_kg: Optional[Decimal] = Field(None, ge=0, description="重量 (kg)")
    standard_productivity: Optional[Decimal] = Field(None, ge=0, description="標準歩掛 (人工/単位)")
    price_update_date: Optional[datetime] = Field(None, description="単価更新日")
    regional_price_diff: Optional[Dict[str, float]] = Field(None, description="地域別価格差 {'tokyo': 1.2, 'osaka': 1.0}")
    
    @field_validator('rental_purchase_type')
    @classmethod
    def validate_rental_purchase_type(cls, v):
        if v is not None and v not in ['rental', 'purchase', 'both', 'レンタル', '購入', '両方']:
            raise ValueError('rental_purchase_type must be rental, purchase, or both')
        return v
    
    @field_validator('regional_price_diff')
    @classmethod
    def validate_regional_price_diff(cls, v):
        if v is not None:
            for region, factor in v.items():
                if factor <= 0:
                    raise ValueError(f'Price factor for {region} must be positive')
        return v


class MaterialCreate(MaterialBase):
    """材料マスタ作成スキーマ"""
    pass


class MaterialUpdate(BaseModel):
    """材料マスタ更新スキーマ"""
    name: Optional[str] = Field(None, min_length=1, max_length=200)
    category: Optional[str] = Field(None, min_length=1, max_length=50)
    specification: Optional[str] = Field(None, max_length=200)
    unit: Optional[str] = Field(None, min_length=1, max_length=20)
    unit_price: Optional[Decimal] = Field(None, ge=0)
    reuse_count: Optional[int] = Field(None, ge=1, le=100)
    stock_quantity: Optional[Decimal] = Field(None, ge=0)
    is_active: Optional[bool] = None
    
    # プロ仕様拡張フィールド
    loss_rate: Optional[Decimal] = Field(None, ge=0, le=100)
    rental_purchase_type: Optional[str] = Field(None, max_length=20)
    min_order_unit: Optional[Decimal] = Field(None, gt=0)
    supplier_name: Optional[str] = Field(None, max_length=200)
    supplier_code: Optional[str] = Field(None, max_length=50)
    weight_kg: Optional[Decimal] = Field(None, ge=0)
    standard_productivity: Optional[Decimal] = Field(None, ge=0)
    price_update_date: Optional[datetime] = None
    regional_price_diff: Optional[Dict[str, float]] = None


class MaterialResponse(MaterialBase):
    """材料マスタレスポンススキーマ"""
    id: int
    actual_unit_price: Optional[Decimal] = Field(None, description="実質単価（単価÷転用回数）")
    reserved_quantity: Decimal = Field(default=Decimal('0.0'), description="引当済在庫（使用予定）")
    available_quantity: Decimal = Field(default=Decimal('0.0'), description="有効在庫数")
    is_active: bool
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True

