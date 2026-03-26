"""
部材マスター（MemberMaster）のPydanticスキーマ定義
積算士ワークフロー: 符号→仕様のマッピングを管理
"""

from typing import Optional, Dict, Any, Union
from uuid import UUID
from pydantic import BaseModel, Field, ConfigDict
from datetime import datetime


class RebarSpec(BaseModel):
    """鉄筋仕様のサブスキーマ"""
    diameter: str = Field(..., description="鉄筋径（D10, D25等）")
    count: Optional[int] = Field(None, description="本数")
    pitch_mm: Optional[int] = Field(None, description="ピッチ（mm）")
    material: str = Field(default="SD345", description="材質（SD295A, SD345等）")


class RebarSpecification(BaseModel):
    """鉄筋仕様の完全定義"""
    main_rebar: Optional[RebarSpec] = Field(None, description="主筋")
    hoop: Optional[RebarSpec] = Field(None, description="フープ筋（柱用）")
    stirrup: Optional[RebarSpec] = Field(None, description="スターラップ筋（梁用）")
    distribution: Optional[RebarSpec] = Field(None, description="配力筋（スラブ用）")


class MemberMasterBase(BaseModel):
    """部材マスターの基本スキーマ"""
    member_code: str = Field(..., description="部材符号（C1, G1, W1, S1等）", min_length=1, max_length=50)
    member_type: str = Field(..., description="部材種別: column, beam, wall, slab")
    member_name: Optional[str] = Field(None, description="部材名称（フル表記）")
    
    # 階層紐づけ
    floor_id: Optional[int] = Field(None, description="対象階のFloorMaster ID")
    floor_name: Optional[str] = Field(None, description="対象階（1F, 2F等、NULLは全階共通）")
    
    # 寸法情報
    width_mm: Optional[float] = Field(None, description="幅（柱・梁用）mm")
    depth_mm: Optional[float] = Field(None, description="奥行/成（柱・梁用）mm")
    height_mm: Optional[float] = Field(None, description="高さ（柱・壁用）mm")
    thickness_mm: Optional[float] = Field(None, description="厚さ（壁・スラブ用）mm")
    
    # コンクリート仕様
    concrete_fc: Optional[int] = Field(None, description="コンクリート設計基準強度 Fc（N/mm²）")
    concrete_slump: Optional[int] = Field(None, description="スランプ値（cm）")
    concrete_type: Optional[str] = Field(None, description="コンクリート種別（普通, 高強度等）")
    
    # 鉄筋仕様
    rebar_spec: Optional[Dict[str, Any]] = Field(None, description="鉄筋仕様（JSON形式）")
    
    # 追加属性
    specifications: Optional[Dict[str, Any]] = Field(None, description="追加仕様（耐火被覆、仕上げ等）")


class MemberMasterCreate(MemberMasterBase):
    """部材マスター作成リクエスト"""
    project_id: UUID = Field(..., description="プロジェクトID")
    
    # 検出元情報
    source_drawing_id: Optional[UUID] = Field(None, description="情報元の図面ID")
    source_page: Optional[int] = Field(None, description="情報元のページ番号")
    detected_by_ai: bool = Field(default=False, description="AIによる検出か")
    ai_confidence: Optional[float] = Field(None, description="AI検出の信頼度 (0.0-1.0)")


class MemberMasterUpdate(BaseModel):
    """部材マスター更新リクエスト"""
    member_code: Optional[str] = None
    member_name: Optional[str] = None
    floor_id: Optional[int] = None
    floor_name: Optional[str] = None
    
    # 寸法
    width_mm: Optional[float] = None
    depth_mm: Optional[float] = None
    height_mm: Optional[float] = None
    thickness_mm: Optional[float] = None
    
    # コンクリート
    concrete_fc: Optional[int] = None
    concrete_slump: Optional[int] = None
    concrete_type: Optional[str] = None
    
    # 鉄筋・追加仕様
    rebar_spec: Optional[Dict[str, Any]] = None
    specifications: Optional[Dict[str, Any]] = None
    
    # 検証
    verified_by_user: Optional[bool] = None


class MemberMasterResponse(MemberMasterBase):
    """部材マスターレスポンス"""
    id: Union[int, UUID, str]
    project_id: UUID
    
    # 検出元情報
    source_drawing_id: Optional[UUID] = None
    source_page: Optional[int] = None
    detected_by_ai: bool = False
    ai_confidence: Optional[float] = None
    verified_by_user: bool = False
    
    # タイムスタンプ
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    
    model_config = ConfigDict(from_attributes=True)


class MemberMasterListResponse(BaseModel):
    """部材マスター一覧レスポンス"""
    items: list[MemberMasterResponse]
    total: int
    
    # グループ化情報（オプション）
    by_type: Optional[Dict[str, int]] = Field(None, description="種別ごとの個数")
    by_floor: Optional[Dict[str, int]] = Field(None, description="階ごとの個数")


class MemberMasterSummary(BaseModel):
    """部材マスターサマリー（符号ごとの使用数）"""
    member_code: str
    member_type: str
    instance_count: Optional[int] = Field(None, description="このマスターを参照するインスタンスの数")
    floor_name: Optional[str] = None
    width_mm: Optional[float] = None
    depth_mm: Optional[float] = None
    height_mm: Optional[float] = None
    thickness_mm: Optional[float] = None
    rebar_spec: Optional[Dict[str, Any]] = None # 鉄筋情報も追加しておく
    
    model_config = ConfigDict(from_attributes=True)
