"""
型枠工事専用のPydanticスキーマ

型枠部位タイプ、歩掛マスタ、材料転用履歴のスキーマを定義
"""
from pydantic import BaseModel, Field
from decimal import Decimal
from typing import Optional, List, Dict, Any
from datetime import date, datetime


# ========== 型枠部位タイプ ==========

class FormworkTypeBase(BaseModel):
    name: str = Field(..., description="部位名(壁、柱、梁、スラブ、階段)")
    code: str = Field(..., description="部位コード(wall, column, beam, slab, stairs)")
    unit: str = Field(default="m2", description="単位")
    calculation_formula: Optional[str] = Field(None, description="計算式のテンプレート")
    required_dimensions: Optional[List[str]] = Field(None, description="必要な寸法項目")
    description: Optional[str] = Field(None, description="説明")


class FormworkTypeCreate(FormworkTypeBase):
    pass


class FormworkTypeUpdate(BaseModel):
    name: Optional[str] = None
    calculation_formula: Optional[str] = None
    required_dimensions: Optional[List[str]] = None
    description: Optional[str] = None
    is_active: Optional[bool] = None


class FormworkTypeResponse(FormworkTypeBase):
    id: int
    is_active: bool
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


# ========== 歩掛マスタ ==========

class LaborProductivityBase(BaseModel):
    """歩掛マスタ基本スキーマ (プロ仕様完全版)"""
    formwork_type_id: int = Field(..., description="型枠部位タイプID")
    labor_type_id: int = Field(..., description="労務種別ID")
    productivity: Decimal = Field(..., gt=0, description="歩掛(人工/m²)")
    unit: str = Field(default="m²", max_length=20, description="単位")
    source: Optional[str] = Field(None, max_length=100, description="データソース")
    remarks: Optional[str] = Field(None, description="備考")
    
    # プロ仕様拡張フィールド
    base_productivity: Optional[Decimal] = Field(None, gt=0, description="基準歩掛")
    height_factor: Optional[Decimal] = Field(default=Decimal('1.0'), ge=1.0, le=2.0, description="高所補正係数")
    narrow_space_factor: Optional[Decimal] = Field(default=Decimal('1.0'), ge=1.0, le=2.0, description="狭小補正係数")
    winter_factor: Optional[Decimal] = Field(default=Decimal('1.0'), ge=1.0, le=1.5, description="冬季補正係数")
    min_productivity: Optional[Decimal] = Field(None, gt=0, description="最小値")
    max_productivity: Optional[Decimal] = Field(None, gt=0, description="最大値")
    work_detail: Optional[str] = Field(None, max_length=50, description="作業内容 (加工/組立/解体)")
    machine_required: Optional[bool] = Field(default=False, description="機械使用有無")
    actual_performance: Optional[Dict[str, Any]] = Field(None, description="実績データ")


class LaborProductivityCreate(LaborProductivityBase):
    """歩掛マスタ作成スキーマ"""
    pass


class LaborProductivityUpdate(BaseModel):
    """歩掛マスタ更新スキーマ"""
    productivity: Optional[Decimal] = Field(None, gt=0)
    unit: Optional[str] = Field(None, max_length=20)
    source: Optional[str] = Field(None, max_length=100)
    remarks: Optional[str] = None
    is_active: Optional[bool] = None
    
    # プロ仕様拡張フィールド
    base_productivity: Optional[Decimal] = Field(None, gt=0)
    height_factor: Optional[Decimal] = Field(None, ge=1.0, le=2.0)
    narrow_space_factor: Optional[Decimal] = Field(None, ge=1.0, le=2.0)
    winter_factor: Optional[Decimal] = Field(None, ge=1.0, le=1.5)
    min_productivity: Optional[Decimal] = Field(None, gt=0)
    max_productivity: Optional[Decimal] = Field(None, gt=0)
    work_detail: Optional[str] = Field(None, max_length=50)
    machine_required: Optional[bool] = None
    actual_performance: Optional[Dict[str, Any]] = None


from src.schemas.labor import LaborTypeResponse

class LaborProductivityResponse(LaborProductivityBase):
    id: int
    is_active: bool
    created_at: datetime
    updated_at: datetime
    formwork_type: Optional[FormworkTypeResponse] = None
    labor_type: Optional[LaborTypeResponse] = None

    class Config:
        from_attributes = True


# ========== 材料転用履歴 ==========

class MaterialReuseHistoryBase(BaseModel):
    material_id: int = Field(..., description="材料ID")
    project_id: int = Field(..., description="プロジェクトID")
    estimation_id: Optional[int] = Field(None, description="積算データID")
    quantity: Decimal = Field(..., description="使用数量")
    reuse_number: int = Field(default=1, description="転用回数")
    condition: Optional[str] = Field(None, description="状態(良好、普通、劣化)")
    can_reuse: bool = Field(default=True, description="次回転用可能か")
    remarks: Optional[str] = Field(None, description="備考")
    used_date: Optional[date] = Field(None, description="使用日")


class MaterialReuseHistoryCreate(MaterialReuseHistoryBase):
    pass


class MaterialReuseHistoryUpdate(BaseModel):
    condition: Optional[str] = None
    can_reuse: Optional[bool] = None
    remarks: Optional[str] = None


class MaterialReuseHistoryResponse(MaterialReuseHistoryBase):
    id: int
    created_at: datetime

    class Config:
        from_attributes = True


# ========== 面積計算リクエスト ==========

class AreaCalculationRequest(BaseModel):
    formwork_type_code: str = Field(..., description="部位コード")
    dimensions: Dict[str, Any] = Field(..., description="寸法データ")
    
    class Config:
        json_schema_extra = {
            "example": {
                "formwork_type_code": "wall",
                "dimensions": {
                    "length": 10.0,
                    "height": 3.0,
                    "count": 2
                }
            }
        }


class AreaCalculationResponse(BaseModel):
    formwork_type_code: str
    dimensions: Dict[str, Any]
    area: Decimal = Field(..., description="計算された面積(m²)")
    formula_used: str = Field(..., description="使用した計算式")
    
    class Config:
        json_schema_extra = {
            "example": {
                "formwork_type_code": "wall",
                "dimensions": {
                    "length": 10.0,
                    "height": 3.0,
                    "count": 2
                },
                "area": "60.00",
                "formula_used": "length × height × 2(両面) × count"
            }
        }


# ========== 材料マスタ拡張 ==========

class MaterialCreateExtended(BaseModel):
    name: str
    category: str
    specification: Optional[str] = None
    unit: str
    unit_price: Decimal
    reuse_count: int = Field(default=1, description="転用回数")


class MaterialUpdateExtended(BaseModel):
    name: Optional[str] = None
    category: Optional[str] = None
    specification: Optional[str] = None
    unit: Optional[str] = None
    unit_price: Optional[Decimal] = None
    reuse_count: Optional[int] = None
    is_active: Optional[bool] = None


class MaterialResponseExtended(BaseModel):
    id: int
    name: str
    category: str
    specification: Optional[str]
    unit: str
    unit_price: Decimal
    reuse_count: int
    actual_unit_price: Optional[Decimal] = Field(None, description="実質単価")
    is_active: bool
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


# ========== 積算明細拡張 ==========

class EstimationItemCreateExtended(BaseModel):
    item_type: str = Field(..., description="material/labor/overhead")
    name: str
    quantity: Decimal
    unit: str
    unit_price: Decimal
    material_id: Optional[int] = None
    labor_type_id: Optional[int] = None
    remarks: Optional[str] = None
    
    # 型枠工事専用フィールド
    formwork_type_id: Optional[int] = Field(None, description="型枠部位タイプID")
    dimensions: Optional[Dict[str, Any]] = Field(None, description="寸法データ")
    labor_productivity_id: Optional[int] = Field(None, description="歩掛ID")


class EstimationItemResponseExtended(BaseModel):
    id: int
    estimation_id: int
    item_type: str
    name: str
    quantity: Decimal
    unit: str
    unit_price: Decimal
    amount: Decimal
    material_id: Optional[int]
    labor_type_id: Optional[int]
    remarks: Optional[str]
    
    # 型枠工事専用フィールド
    formwork_type_id: Optional[int]
    dimensions: Optional[Dict[str, Any]]
    area: Optional[Decimal]
    labor_productivity_id: Optional[int]
    calculated_labor_hours: Optional[Decimal]
    
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


# ========== 型枠構成マスタ (材料分解) ==========

class FormworkCompositionBase(BaseModel):
    formwork_type_id: int = Field(..., description="型枠部位タイプID")
    material_id: int = Field(..., description="材料ID")
    quantity_factor: Decimal = Field(..., description="必要数量係数(1m2あたり)")
    loss_rate: Decimal = Field(default=0.0, description="ロス率(%)")


class FormworkCompositionCreate(FormworkCompositionBase):
    pass


class FormworkCompositionUpdate(BaseModel):
    quantity_factor: Optional[Decimal] = None
    loss_rate: Optional[Decimal] = None


class FormworkCompositionResponse(FormworkCompositionBase):
    id: int
    material_name: Optional[str] = Field(None, description="材料名")
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class CompositionBreakdownRequest(BaseModel):
    formwork_type_id: int
    area: Decimal


class BreakdownResult(BaseModel):
    material_id: int
    material_name: str
    quantity: Decimal
    unit: str
    unit_price: Decimal
    amount: Decimal
    remarks: Optional[str] = None
