"""
空間データ（Spatial Data）のPydanticスキーマ定義
GeoAlchemy2とShapelyを使用した空間型の入出力処理
"""

from typing import Any, Optional, Dict, Union
from uuid import UUID
from pydantic import BaseModel, Field, ConfigDict
from pydantic.functional_serializers import PlainSerializer
from pydantic.functional_validators import BeforeValidator
from typing_extensions import Annotated
from geoalchemy2.elements import WKBElement, WKTElement
from geoalchemy2.shape import to_shape, from_shape
from shapely.geometry import shape, mapping
from datetime import datetime
from app.schemas.member_master_schemas import MemberMasterResponse


# --- 1. バリデーションロジック (Input) ---
def validate_geometry(v: Any) -> Any:
    """
    入力データを検証し、Shapely幾何学オブジェクトまたはWKT文字列に変換する。
    - APIからの入力 (Dict/GeoJSON) -> WKT文字列
    - APIからの入力 (WKT文字列) -> そのまま返す
    - DBからの入力 (WKBElement) -> そのまま通過
    """
    if v is None:
        return None
    if isinstance(v, (WKBElement, WKTElement)):
        return v
    if isinstance(v, dict):
        # GeoJSON辞書を受け取った場合、Shapely経由でWKT文字列に変換
        try:
            shapely_geom = shape(v)
            return shapely_geom.wkt  # WKT文字列を返す
        except Exception:
            raise ValueError("Invalid GeoJSON format")
    if isinstance(v, str):
        # WKT文字列の場合はそのまま返す（GeoAlchemy2が処理する）
        return v
    return v


# --- 2. シリアライズロジック (Output) ---
def serialize_geometry(v: Any) -> Optional[Dict]:
    """
    DBの空間データをAPIレスポンス用のGeoJSON Dictに変換する。
    """
    if v is None:
        return None
    
    try:
        from geoalchemy2.elements import WKBElement, WKTElement
        from geoalchemy2.shape import to_shape
        from shapely.geometry import mapping
        
        if isinstance(v, (WKBElement, WKTElement)):
            # GeoAlchemy要素 -> Shapely -> GeoJSON Dict
            return mapping(to_shape(v))
        if hasattr(v, "__geo_interface__"):
            return mapping(v)
            
        # If it's a string (WKT), try to parse it
        if isinstance(v, str):
             # Basic WKT check
             if v.startswith("POINT") or v.startswith("POLYGON") or v.startswith("LINESTRING"):
                 from shapely import wkt
                 return mapping(wkt.loads(v))
                 
        return v
    except Exception as e:
        # Fallback to string representation to avoid 500 error
        print(f"[ERROR] Serialization failed for geometry: {e}")
        return {"error": "Serialization failed", "raw": str(v)}


# --- 3. カスタム型の定義 ---
GeometryField = Annotated[
    Any,  # 許容する入力型
    BeforeValidator(validate_geometry),  # 入力時の処理
    PlainSerializer(serialize_geometry, return_type=Optional[Dict]),  # 出力時の処理 (JSON化)
]


# --- 4. スキーマ定義 ---

class SpatialColumnBase(BaseModel):
    """柱の基本スキーマ"""
    width_mm: float = Field(..., description="幅（mm）")
    depth_mm: float = Field(..., description="奥行き（mm）")
    height_mm: float = Field(..., description="高さ（mm）")
    column_type_name: Optional[str] = Field(None, description="柱タイプ名")


class SpatialColumnCreate(SpatialColumnBase):
    """柱作成リクエスト"""
    project_id: UUID = Field(..., description="プロジェクトID")
    geometry: GeometryField


class SpatialColumnResponse(SpatialColumnBase):
    """柱レスポンス"""
    id: Union[int, UUID, str]
    project_id: UUID
    geometry: GeometryField
    net_geometry: Optional[GeometryField] = Field(None, description="減算後のジオメトリ")

# ... (Previous code)

    gross_volume_m3: Optional[float] = Field(None, description="総体積（m³）")
    net_volume_m3: Optional[float] = Field(None, description="正味体積（m³）")
    formwork_area_sqm: Optional[float] = Field(None, description="型枠面積（m²）")
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    
    # レイヤー管理フィールド
    layer: str = Field(default='L2_CONFIRMED', description="L1_AI or L2_CONFIRMED")
    status: str = Field(default='confirmed', description="ai_suggestion, confirmed, manual")
    confidence: Optional[float] = Field(None, description="AI confidence score (0.0-1.0)")
    edited_by_user: bool = Field(default=False, description="User has edited this element")
    original_ai_data: Optional[Any] = Field(None, description="Original AI output for history (dict or list)")

    # ============================================================
    # 階層・配置情報（3D表示用）
    # ============================================================
    floor: Optional[str] = Field(None, description="階層（1F, 2F等）")
    floor_level_mm: Optional[float] = Field(None, description="FL（床レベル）mm")
    z_offset_mm: Optional[float] = Field(0, description="FLからのZ方向オフセット")
    
    # 通り芯基準配置
    grid_x: Optional[str] = Field(None, description="X方向通り芯名")
    grid_y: Optional[str] = Field(None, description="Y方向通り芯名")
    offset_x_mm: Optional[float] = Field(0, description="X方向オフセット")
    offset_y_mm: Optional[float] = Field(0, description="Y方向オフセット")
    
    # 部材識別
    member_name: Optional[str] = Field(None, description="部材名（C1, C2等）")
    member_master: Optional[MemberMasterResponse] = Field(None, description="部材マスター情報")
    
    # 図面参照情報（2D表示用ページフィルタ）
    source_drawing_id: Optional[UUID] = Field(None, description="参照元図面ID")
    source_page: Optional[int] = Field(None, description="参照元ページ番号")
    source_drawing_type: Optional[str] = Field(None, description="structural, design, section, plan")
    
    model_config = ConfigDict(from_attributes=True)


class SpatialBeamBase(BaseModel):
    """梁の基本スキーマ"""
    width_mm: float = Field(..., description="幅（mm）")
    height_mm: float = Field(..., description="高さ（mm）")
    length_mm: float = Field(..., description="長さ（mm）")
    beam_type_name: Optional[str] = Field(None, description="梁タイプ名")


class SpatialBeamCreate(SpatialBeamBase):
    """梁作成リクエスト"""
    project_id: UUID = Field(..., description="プロジェクトID")
    geometry: GeometryField


class SpatialBeamResponse(SpatialBeamBase):
    """梁レスポンス"""
    id: Union[int, UUID, str]
    project_id: UUID
    geometry: GeometryField
    net_geometry: Optional[GeometryField] = Field(None, description="減算後のジオメトリ")
    gross_volume_m3: Optional[float] = Field(None, description="総体積（m³）")
    net_volume_m3: Optional[float] = Field(None, description="正味体積（m³）")
    formwork_area_sqm: Optional[float] = Field(None, description="型枠面積（m²）")
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    
    # レイヤー管理フィールド
    layer: str = Field(default='L2_CONFIRMED', description="L1_AI or L2_CONFIRMED")
    status: str = Field(default='confirmed', description="ai_suggestion, confirmed, manual")
    confidence: Optional[float] = Field(None, description="AI confidence score (0.0-1.0)")
    edited_by_user: bool = Field(default=False, description="User has edited this element")
    original_ai_data: Optional[Any] = Field(None, description="Original AI output for history (dict or list)")

    # ============================================================
    # 階層・配置情報（3D表示用）
    # ============================================================
    floor: Optional[str] = Field(None, description="階層（1F, 2F等）")
    floor_level_mm: Optional[float] = Field(None, description="FL（床レベル）mm")
    z_offset_mm: Optional[float] = Field(0, description="FLからのZ方向オフセット")
    
    # 通り芯基準配置
    start_grid_x: Optional[str] = Field(None, description="始点X方向通り芯名")
    start_grid_y: Optional[str] = Field(None, description="始点Y方向通り芯名")
    end_grid_x: Optional[str] = Field(None, description="終点X方向通り芯名")
    end_grid_y: Optional[str] = Field(None, description="終点Y方向通り芯名")
    
    # 部材識別
    member_name: Optional[str] = Field(None, description="部材名（G1, B1等）")
    member_master: Optional[MemberMasterResponse] = Field(None, description="部材マスター情報")
    
    # 図面参照情報（2D表示用ページフィルタ）
    source_drawing_id: Optional[UUID] = Field(None, description="参照元図面ID")
    source_page: Optional[int] = Field(None, description="参照元ページ番号")
    source_drawing_type: Optional[str] = Field(None, description="structural, design, section, plan")
    
    model_config = ConfigDict(from_attributes=True)


class SpatialWallBase(BaseModel):
    """壁の基本スキーマ"""
    thickness_mm: float = Field(..., description="厚さ（mm）")
    height_mm: float = Field(..., description="高さ（mm）")
    wall_type_name: Optional[str] = Field(None, description="壁タイプ名")


class SpatialWallCreate(SpatialWallBase):
    """壁作成リクエスト"""
    project_id: UUID = Field(..., description="プロジェクトID")
    geometry: GeometryField


class SpatialWallResponse(SpatialWallBase):
    """壁レスポンス"""
    id: Union[int, UUID, str]
    project_id: UUID
    geometry: GeometryField
    net_geometry: Optional[GeometryField] = Field(None, description="減算後のジオメトリ")
    gross_area_sqm: Optional[float] = Field(None, description="総面積（m²）")
    deduction_area_sqm: Optional[float] = Field(None, description="控除面積（m²）")
    net_area_sqm: Optional[float] = Field(None, description="正味面積（m²）")
    gross_volume_m3: Optional[float] = Field(None, description="総体積（m³）")
    net_volume_m3: Optional[float] = Field(None, description="正味体積（m³）")
    formwork_area_sqm: Optional[float] = Field(None, description="型枠面積（m²）")
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    
    # レイヤー管理フィールド
    layer: str = Field(default='L2_CONFIRMED', description="L1_AI or L2_CONFIRMED")
    status: str = Field(default='confirmed', description="ai_suggestion, confirmed, manual")
    confidence: Optional[float] = Field(None, description="AI confidence score (0.0-1.0)")
    edited_by_user: bool = Field(default=False, description="User has edited this element")
    original_ai_data: Optional[Any] = Field(None, description="Original AI output for history (dict or list)")

    # ============================================================
    # 階層・配置情報（3D表示用）
    # ============================================================
    floor: Optional[str] = Field(None, description="階層（1F, 2F等）")
    floor_level_mm: Optional[float] = Field(None, description="FL（床レベル）mm")
    z_offset_mm: Optional[float] = Field(0, description="FLからのZ方向オフセット")
    
    # 通り芯基準配置
    start_grid_x: Optional[str] = Field(None, description="始点X方向通り芯名")
    start_grid_y: Optional[str] = Field(None, description="始点Y方向通り芯名")
    end_grid_x: Optional[str] = Field(None, description="終点X方向通り芯名")
    end_grid_y: Optional[str] = Field(None, description="終点Y方向通り芯名")
    
    # 部材識別
    member_name: Optional[str] = Field(None, description="部材名（W1, W2等）")
    member_master: Optional[MemberMasterResponse] = Field(None, description="部材マスター情報")
    
    # 図面参照情報（2D表示用ページフィルタ）
    source_drawing_id: Optional[UUID] = Field(None, description="参照元図面ID")
    source_page: Optional[int] = Field(None, description="参照元ページ番号")
    source_drawing_type: Optional[str] = Field(None, description="structural, design, section, plan")
    
    model_config = ConfigDict(from_attributes=True)


class SpatialSlabBase(BaseModel):
    """スラブの基本スキーマ"""
    thickness_mm: float = Field(..., description="厚さ（mm）")
    slab_type_name: Optional[str] = Field(None, description="スラブタイプ名")


class SpatialSlabCreate(SpatialSlabBase):
    """スラブ作成リクエスト"""
    project_id: UUID = Field(..., description="プロジェクトID")
    geometry: GeometryField


class SpatialSlabResponse(SpatialSlabBase):
    """スラブレスポンス"""
    id: Union[int, UUID, str]
    project_id: UUID
    geometry: GeometryField
    net_geometry: Optional[GeometryField] = Field(None, description="減算後のジオメトリ")
    gross_area_sqm: Optional[float] = Field(None, description="総面積（m²）")
    deduction_area_sqm: Optional[float] = Field(None, description="控除面積（m²）")
    net_area_sqm: Optional[float] = Field(None, description="正味面積（m²）")
    gross_volume_m3: Optional[float] = Field(None, description="総体積（m³）")
    net_volume_m3: Optional[float] = Field(None, description="正味体積（m³）")
    formwork_area_sqm: Optional[float] = Field(None, description="型枠面積（m²）")
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    
    # レイヤー管理フィールド
    layer: str = Field(default='L2_CONFIRMED', description="L1_AI or L2_CONFIRMED")
    status: str = Field(default='confirmed', description="ai_suggestion, confirmed, manual")
    confidence: Optional[float] = Field(None, description="AI confidence score (0.0-1.0)")
    edited_by_user: bool = Field(default=False, description="User has edited this element")
    original_ai_data: Optional[Any] = Field(None, description="Original AI output for history (dict or list)")

    # ============================================================
    # 階層・配置情報（3D表示用）
    # ============================================================
    floor: Optional[str] = Field(None, description="階層（1F, 2F等）")
    floor_level_mm: Optional[float] = Field(None, description="FL（床レベル）mm")
    z_offset_mm: Optional[float] = Field(0, description="FLからのZ方向オフセット")
    
    # 通り芯基準配置
    grid_x_from: Optional[str] = Field(None, description="X方向開始通り芯名")
    grid_x_to: Optional[str] = Field(None, description="X方向終了通り芯名")
    grid_y_from: Optional[str] = Field(None, description="Y方向開始通り芯名")
    grid_y_to: Optional[str] = Field(None, description="Y方向終了通り芯名")

    # 部材識別
    member_name: Optional[str] = Field(None, description="部材名（S1, S2等）")
    member_master: Optional[MemberMasterResponse] = Field(None, description="部材マスター情報")
    
    # 図面参照情報（2D表示用ページフィルタ）
    source_drawing_id: Optional[UUID] = Field(None, description="参照元図面ID")
    source_page: Optional[int] = Field(None, description="参照元ページ番号")
    source_drawing_type: Optional[str] = Field(None, description="structural, design, section, plan")
    
    model_config = ConfigDict(from_attributes=True)
