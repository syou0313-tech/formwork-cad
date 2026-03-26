"""
積算データスキーマ

積算区分（Estimation）と明細（EstimationItem）のPydanticモデル
"""
from pydantic import BaseModel, Field
from datetime import datetime
from typing import List, Optional


# --- EstimationItem (明細) Schemas ---

class EstimationItemBase(BaseModel):
    item_type: str = Field(..., description="区分（material, labor, overhead）")
    name: str = Field(..., description="名称・符号（C1, G1など）")
    quantity: float = Field(..., description="数量")
    unit: str = Field(..., description="単位（m2, m3, 箇所など）")
    unit_price: float = Field(0.0, description="単価")
    amount: float = Field(0.0, description="金額")
    remarks: Optional[str] = Field(None, description="備考")

    material_id: Optional[int] = Field(None, description="紐づく材料ID")
    stock_allocated: Optional[float] = Field(0.0, description="在庫充当数")
    purchase_required: Optional[float] = Field(0.0, description="購入必要数")


class EstimationItemCreate(EstimationItemBase):
    pass


class EstimationItemUpdate(BaseModel):
    item_type: Optional[str] = None
    name: Optional[str] = None
    quantity: Optional[float] = None
    unit: Optional[str] = None
    unit_price: Optional[float] = None
    amount: Optional[float] = None
    remarks: Optional[str] = None


class EstimationItemResponse(EstimationItemBase):
    id: int
    estimation_id: int
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


# --- Estimation (積算区分) Schemas ---

class EstimationBase(BaseModel):
    name: str = Field(..., description="積算区分名（1階、2階、A工区など）")
    status: str = Field("draft", description="ステータス（draft, completedなど）")


class EstimationCreate(EstimationBase):
    pass


class EstimationUpdate(BaseModel):
    name: Optional[str] = None
    status: Optional[str] = None


class EstimationResponse(EstimationBase):
    id: int
    project_id: int
    created_at: datetime
    updated_at: datetime
    items: List[EstimationItemResponse] = []

    class Config:
        from_attributes = True


class EstimationListResponse(BaseModel):
    id: int
    project_id: int
    name: str
    status: str
    created_at: datetime
    updated_at: datetime
    item_count: int

    class Config:
        from_attributes = True
