"""
部材手動入力用のスキーマ定義

AI解析に依存せず、積算士が直接部材データを入力するためのスキーマ。
"""

from pydantic import BaseModel, Field, validator
from typing import Optional, Literal
from enum import Enum


class MemberType(str, Enum):
    """部材タイプ"""
    COLUMN = "column"
    BEAM = "beam"
    WALL = "wall"
    SLAB = "slab"


class Position2D(BaseModel):
    """2D座標"""
    x: float = Field(..., description="X座標 (mm)")
    y: float = Field(..., description="Y座標 (mm)")


class ColumnDimensions(BaseModel):
    """柱の寸法"""
    width: float = Field(..., gt=0, description="幅 (mm)")
    depth: float = Field(..., gt=0, description="奥行 (mm)")
    height: float = Field(..., gt=0, description="高さ (mm)")


class BeamDimensions(BaseModel):
    """梁の寸法"""
    width: float = Field(..., gt=0, description="幅 (mm)")
    depth: float = Field(..., gt=0, description="せい (mm)")
    length: float = Field(..., gt=0, description="長さ (mm)")


class WallDimensions(BaseModel):
    """壁の寸法"""
    length: float = Field(..., gt=0, description="長さ (mm)")
    height: float = Field(..., gt=0, description="高さ (mm)")
    thickness: float = Field(..., gt=0, description="厚さ (mm)")


class SlabDimensions(BaseModel):
    """スラブの寸法"""
    width: float = Field(..., gt=0, description="幅 (mm)")
    length: float = Field(..., gt=0, description="長さ (mm)")
    thickness: float = Field(..., gt=0, description="厚さ (mm)")


class ManualMemberInput(BaseModel):
    """手動部材入力リクエスト"""
    member_type: MemberType = Field(..., description="部材タイプ")
    position: Position2D = Field(..., description="配置座標")
    layer: str = Field(default="default", description="レイヤー名")
    
    # 部材タイプに応じた寸法（いずれか1つのみ設定）
    column_dimensions: Optional[ColumnDimensions] = None
    beam_dimensions: Optional[BeamDimensions] = None
    wall_dimensions: Optional[WallDimensions] = None
    slab_dimensions: Optional[SlabDimensions] = None
    
    @validator('column_dimensions', 'beam_dimensions', 'wall_dimensions', 'slab_dimensions')
    def validate_dimensions(cls, v, values):
        """部材タイプに応じた寸法が設定されているか検証"""
        if 'member_type' not in values:
            return v
        
        member_type = values['member_type']
        
        # 部材タイプに応じた寸法チェック
        if member_type == MemberType.COLUMN and v is None and values.get('column_dimensions') is None:
            raise ValueError("柱の寸法が必要です")
        elif member_type == MemberType.BEAM and v is None and values.get('beam_dimensions') is None:
            raise ValueError("梁の寸法が必要です")
        elif member_type == MemberType.WALL and v is None and values.get('wall_dimensions') is None:
            raise ValueError("壁の寸法が必要です")
        elif member_type == MemberType.SLAB and v is None and values.get('slab_dimensions') is None:
            raise ValueError("スラブの寸法が必要です")
        
        return v


class CSVImportRow(BaseModel):
    """CSVインポート行"""
    member_type: str = Field(..., description="部材タイプ（柱/梁/壁/スラブ）")
    width: Optional[float] = Field(None, description="幅 (mm)")
    depth_or_sei: Optional[float] = Field(None, description="奥行/せい (mm)")
    height_or_length: Optional[float] = Field(None, description="高さ/長さ (mm)")
    thickness: Optional[float] = Field(None, description="厚さ (mm)")
    x: float = Field(..., description="X座標 (mm)")
    y: float = Field(..., description="Y座標 (mm)")
    layer: str = Field(default="default", description="レイヤー名")


class ManualMemberResponse(BaseModel):
    """手動部材入力レスポンス"""
    id: str = Field(..., description="部材ID")
    member_type: MemberType
    position: Position2D
    layer: str
    formwork_area: float = Field(..., description="型枠面積 (㎡)")
    created_at: str = Field(..., description="作成日時")


class CSVImportResponse(BaseModel):
    """CSVインポートレスポンス"""
    total_rows: int = Field(..., description="総行数")
    success_count: int = Field(..., description="成功数")
    error_count: int = Field(..., description="エラー数")
    errors: list[str] = Field(default_factory=list, description="エラーメッセージ")
    created_members: list[ManualMemberResponse] = Field(default_factory=list, description="作成された部材")
