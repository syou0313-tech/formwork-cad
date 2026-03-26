"""
幾何学的矛盾検出スキーマ

Neuro-Symbolic AI積算システムの検証レイヤー
"""

from pydantic import BaseModel, Field
from typing import Literal, List, Optional

class Contradiction(BaseModel):
    """幾何学的矛盾"""
    
    type: Literal[
        "floating_wall",      # 浮遊壁（柱と接続なし）
        "floating_beam",      # 浮遊梁（柱と接続なし）
        "overlapping_members", # 重複部材
        "area_anomaly",       # 面積異常
        "missing_connection", # 接続欠如
        "invalid_geometry"    # 不正ジオメトリ
    ] = Field(description="矛盾のタイプ")
    
    element_id: str = Field(description="問題のある部材ID")
    
    message: str = Field(description="矛盾の説明")
    
    severity: Literal["low", "medium", "high"] = Field(
        description="重要度"
    )
    
    geometry: Optional[str] = Field(
        default=None,
        description="問題箇所のジオメトリ（WKT形式）"
    )
    
    suggestion: Optional[str] = Field(
        default=None,
        description="修正提案"
    )

class ValidationResult(BaseModel):
    """検証結果"""
    
    project_id: str = Field(description="プロジェクトID")
    
    contradictions: List[Contradiction] = Field(
        default_factory=list,
        description="検出された矛盾のリスト"
    )
    
    is_valid: bool = Field(description="検証が成功したか")
    
    iteration: int = Field(
        default=0,
        description="反復回数"
    )
    
    total_members: int = Field(
        default=0,
        description="検証した部材の総数"
    )
