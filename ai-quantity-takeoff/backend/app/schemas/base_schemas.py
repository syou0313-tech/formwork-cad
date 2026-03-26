from pydantic import BaseModel, Field
from typing import List, Literal, Optional
from enum import Enum

class DrawingType(str, Enum):
    """図面の種類"""
    ARCHITECTURAL = "architectural"  # 意匠図
    STRUCTURAL = "structural"        # 構造図
    EQUIPMENT = "equipment"          # 設備図
    UNKNOWN = "unknown"              # 不明


class Point2D(BaseModel):
    x: float
    y: float

class RoomDefinition(BaseModel):
    id: str = Field(..., description="Unique ID for the room")
    name: str = Field(..., description="Room name (e.g., Living Room)")
    category: Literal["living", "wet_area", "corridor", "outdoor", "other"] = Field(..., description="Room category")
    polygon_vertices: List[Point2D] = Field(..., description="Ordered list of vertices defining the floor")
    detected_materials: Optional[List[str]] = Field(default=[], description="Detected material notes")
    ceiling_height: Optional[float] = Field(default=None, description="Detected ceiling height in meters (e.g., 2.5). Null if not found.")
    # Phase 8.5: Cost Linkage
    cost_info: Optional[dict] = Field(default=None, description="Linked Daika cost information")

class ScaleInfo(BaseModel):
    raw_text: str = Field(..., description="Scale text detected (e.g., 1/100)")
    pixels_per_meter: float = Field(..., description="Calculated pixels per meter")

class FeatureDefinition(BaseModel):
    id: str = Field(..., description="Unique ID for the feature")
    name: str = Field(..., description="Feature name (e.g., Window A, Column)")
    type: Literal["opening", "column", "void", "stairs", "elevator", "other"] = Field(..., description="Type of feature")
    polygon_vertices: List[Point2D] = Field(..., description="Ordered list of vertices")
    parent_room_id: Optional[str] = Field(None, description="ID of the room containing this feature (if known)")



class AnalysisRequest(BaseModel):
    file_path: str = Field(..., description="Path to the uploaded file relative to the storage root")


# ============================================================================
# MLIT (国土交通省) 公共建築工事数量積算基準 関連スキーマ
# ============================================================================

class MLITComplianceSettings(BaseModel):
    """MLIT基準設定"""
    enabled: bool = Field(default=False, description="MLIT基準を適用するか")
    opening_threshold_sqm: float = Field(default=0.5, description="開口部控除の閾値（㎡）。この値以下は控除しない")
    small_opening_threshold_sqm: float = Field(default=0.1, description="小開口部の閾値（㎡）。この値以下は完全無視")
    haunch_calculation_method: Literal["include", "exclude", "half"] = Field(
        default="include", 
        description="ハンチの取り扱い: include=全額含む, exclude=除外, half=半分"
    )
    rounding_rule: Literal["up", "down", "nearest"] = Field(
        default="up",
        description="端数処理: up=切り上げ, down=切り捨て, nearest=四捨五入"
    )
    rounding_precision: int = Field(default=2, description="端数処理の桁数（小数点以下）")


class DeductionDetail(BaseModel):
    """控除詳細"""
    element_id: str = Field(..., description="要素ID")
    element_name: str = Field(..., description="要素名（例: 窓W1）")
    geometric_area: float = Field(..., description="幾何学的な面積（㎡）")
    deducted_area: float = Field(..., description="実際に控除された面積（㎡）")
    reason: str = Field(..., description="控除理由（例: 0.5㎡以下のため控除なし）")
    mlit_rule_applied: Optional[str] = Field(None, description="適用されたMLIT基準ルール")


class MLITComplianceResult(BaseModel):
    """MLIT基準適用結果"""
    enabled: bool = Field(..., description="MLIT基準が適用されたか")
    geometric_area: float = Field(..., description="AIが計算した幾何学的な面積（㎡）")
    mlit_compliant_area: float = Field(..., description="MLIT基準適用後の面積（㎡）")
    deduction_details: List[DeductionDetail] = Field(default=[], description="控除詳細リスト")
    applied_rules: List[str] = Field(default=[], description="適用されたルール一覧")
    settings: MLITComplianceSettings = Field(..., description="使用された設定")


class FormworkCostBreakdown(BaseModel):
    """型枠コスト計算結果"""
    area_sqm: float = Field(..., description="計算対象面積")
    ceiling_height_m: float = Field(..., description="階高")
    support_type: str = Field(..., description="選定された支保工タイプ")
    reuse_count: int = Field(..., description="転用回数")
    finish_type: str = Field(default="standard", description="仕上げ区分（standard/exposed/coated）")
    base_unit_cost: float = Field(..., description="基本単価（材料費）")
    depreciation_cost: float = Field(..., description="償却後単価")
    support_premium: float = Field(..., description="支保工割増単価")
    final_unit_cost: float = Field(..., description="最終単価")
    total_cost: float = Field(..., description="総額")
    cost_details: dict = Field(..., description="詳細内訳")


# Forward reference update for TakeoffResult
class TakeoffResult(BaseModel):
    scale_info: ScaleInfo
    rooms: List[RoomDefinition]
    features: List[FeatureDefinition] = Field(default=[], description="Detected features like openings, columns, etc.")
    metadata: Optional[dict] = Field(default={}, description="Additional metadata like classification info")
    drawing_type: Optional[DrawingType] = Field(default=DrawingType.UNKNOWN, description="Type of drawing (architectural, structural, etc.)")
    mlit_compliance: Optional[MLITComplianceResult] = Field(default=None, description="MLIT基準適用結果")
    formwork_cost: Optional[FormworkCostBreakdown] = Field(default=None, description="型枠コスト計算結果")


class FormworkSettings(BaseModel):
    """型枠計算設定"""
    reuse_count: int = Field(default=3, description="転用回数")
    finish_type: Literal["standard", "exposed", "coated"] = Field(default="standard", description="仕上げ区分")
    ceiling_height_override: Optional[float] = Field(None, description="階高上書き設定（m）。指定がない場合は部屋ごとの高さを使用")
    formwork_type: Literal["wall", "slab", "beam", "column", "stairs"] = Field(default="wall", description="計算対象の型枠タイプ")

class RecalculationRequest(BaseModel):
    """再計算リクエスト"""
    scale_info: ScaleInfo
    rooms: List[RoomDefinition]
    features: List[FeatureDefinition] = Field(default=[])
    mlit_settings: Optional[MLITComplianceSettings] = Field(default=None, description="MLIT基準設定（変更する場合）")
    formwork_settings: Optional[FormworkSettings] = Field(default=None, description="型枠設定（変更する場合）")


