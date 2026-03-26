"""
コンクリート種別のPydanticスキーマ

コンクリート種別マスタと体積計算のスキーマを定義
"""
from pydantic import BaseModel, Field
from decimal import Decimal
from typing import Optional, Dict, Any
from datetime import datetime


# ========== コンクリート種別マスタ ==========

class ConcreteTypeBase(BaseModel):
    """コンクリート種別マスタ基本スキーマ (プロ仕様完全版)"""
    name: str = Field(..., min_length=1, max_length=100, description="名称(普通コンクリート等)")
    strength_grade: str = Field(..., min_length=1, max_length=20, description="呼び強度(18N, 21N, 24N, 27N等)")
    slump: Optional[str] = Field(None, max_length=20, description="スランプ(8cm, 12cm, 15cm, 18cm等)")
    max_aggregate_size: Optional[int] = Field(None, gt=0, le=40, description="粗骨材最大寸法(mm)")
    unit_price: Decimal = Field(..., ge=0, description="単価(円/m³)")
    unit: str = Field(default="m³", max_length=20, description="単位")
    
    # プロ仕様拡張フィールド
    cement_type: Optional[str] = Field(None, max_length=50, description="セメント種類 (普通/早強/高炉)")
    admixture: Optional[str] = Field(None, max_length=200, description="混和剤 (AE剤/減水剤等)")
    transport_distance_km: Optional[Decimal] = Field(None, ge=0, description="運搬距離 (km)")
    min_order_volume: Optional[Decimal] = Field(default=Decimal('0.5'), gt=0, description="最小発注量 (m³)")
    curing_days: Optional[int] = Field(None, ge=1, le=90, description="養生日数")


class ConcreteTypeCreate(ConcreteTypeBase):
    """コンクリート種別マスタ作成スキーマ"""
    pass


class ConcreteTypeUpdate(BaseModel):
    """コンクリート種別マスタ更新スキーマ"""
    name: Optional[str] = Field(None, min_length=1, max_length=100)
    strength_grade: Optional[str] = Field(None, min_length=1, max_length=20)
    slump: Optional[str] = Field(None, max_length=20)
    max_aggregate_size: Optional[int] = Field(None, gt=0, le=40)
    unit_price: Optional[Decimal] = Field(None, ge=0)
    unit: Optional[str] = Field(None, max_length=20)
    is_active: Optional[bool] = None
    
    # プロ仕様拡張フィールド
    cement_type: Optional[str] = Field(None, max_length=50)
    admixture: Optional[str] = Field(None, max_length=200)
    transport_distance_km: Optional[Decimal] = Field(None, ge=0)
    min_order_volume: Optional[Decimal] = Field(None, gt=0)
    curing_days: Optional[int] = Field(None, ge=1, le=90)


class ConcreteTypeResponse(ConcreteTypeBase):
    """コンクリート種別マスタレスポンススキーマ"""
    id: int
    is_active: bool
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


# ========== 体積計算リクエスト/レスポンス ==========

class VolumeCalculationRequest(BaseModel):
    formwork_type_code: str = Field(..., description="部位コード(wall, column, beam, slab, stairs)")
    dimensions: Dict[str, Any] = Field(..., description="寸法データ")
    thickness: Optional[Decimal] = Field(None, description="厚さ(mm) - 壁、スラブで必要")
    loss_rate: Decimal = Field(default=Decimal("0.05"), description="ロス率(デフォルト5%)")
    
    class Config:
        json_schema_extra = {
            "example": {
                "formwork_type_code": "wall",
                "dimensions": {
                    "length": 10.0,
                    "height": 3.0,
                    "count": 1
                },
                "thickness": 150,
                "loss_rate": 0.05
            }
        }


class VolumeCalculationResponse(BaseModel):
    formwork_type_code: str
    dimensions: Dict[str, Any]
    thickness: Optional[Decimal]
    volume: Decimal = Field(..., description="体積(m³)")
    concrete_quantity: Decimal = Field(..., description="コンクリート数量(m³、ロス率適用後)")
    loss_rate: Decimal
    formula_used: str = Field(..., description="使用した計算式")
    
    class Config:
        json_schema_extra = {
            "example": {
                "formwork_type_code": "wall",
                "dimensions": {
                    "length": 10.0,
                    "height": 3.0,
                    "count": 1
                },
                "thickness": 150,
                "volume": "4.500",
                "concrete_quantity": "4.725",
                "loss_rate": 0.05,
                "formula_used": "長さ(10m) × 高さ(3m) × 厚さ(150mm) × 枚数(1)"
            }
        }
