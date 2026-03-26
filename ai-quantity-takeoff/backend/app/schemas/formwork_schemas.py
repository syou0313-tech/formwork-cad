"""
型枠仕様スキーマ

Pydantic v2を使用した型枠仕様のデータモデル
"""

from pydantic import BaseModel, Field
from typing import Optional, Literal

class FormworkSpecification(BaseModel):
    """型枠仕様スキーマ"""
    
    formwork_type: Literal["普通合板", "化粧", "打放し"] = Field(
        description="型枠種別"
    )
    
    finish_type: Optional[str] = Field(
        default=None,
        description="仕上げ指定（打放しB種、塗装等）"
    )
    
    special_notes: Optional[str] = Field(
        default=None,
        description="特記事項"
    )
    
    confidence: float = Field(
        ge=0.0, le=1.0,
        description="抽出の信頼度"
    )
    
    class Config:
        json_schema_extra = {
            "example": {
                "formwork_type": "普通合板",
                "finish_type": "塗装仕上げ",
                "special_notes": "転用回数は3回とする",
                "confidence": 0.85
            }
        }
