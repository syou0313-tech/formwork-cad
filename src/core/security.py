"""
セキュリティ強化 - 入力バリデーション
"""
from pydantic import BaseModel, Field, validator
from decimal import Decimal
from typing import Optional


class SecureProductivityRequest(BaseModel):
    """補正計算リクエスト - セキュリティ強化版"""
    base_productivity: Decimal = Field(..., gt=0, le=10, description="基準歩掛 (0-10)")
    is_high_place: bool = Field(default=False)
    height_meters: Optional[Decimal] = Field(None, ge=0, le=1000, description="高さ (0-1000m)")
    is_narrow_space: bool = Field(default=False)
    is_winter: bool = Field(default=False)
    custom_factor: Optional[Decimal] = Field(None, ge=0.1, le=10.0, description="カスタム補正係数")
    
    @validator('height_meters')
    def validate_height(cls, v, values):
        """高所作業の場合、高さは必須"""
        if values.get('is_high_place') and v is None:
            raise ValueError('高所作業の場合、高さは必須です')
        return v
    
    class Config:
        # 追加フィールドを許可しない
        extra = 'forbid'


class SecureMaterialCreate(BaseModel):
    """材料作成リクエスト - セキュリティ強化版"""
    name: str = Field(..., min_length=1, max_length=200, description="材料名")
    unit: str = Field(..., min_length=1, max_length=20, description="単位")
    unit_price: Decimal = Field(..., ge=0, le=9999999999, description="単価")
    category: Optional[str] = Field(None, max_length=100)
    supplier_code: Optional[str] = Field(None, max_length=50)
    
    @validator('name', 'unit', 'category', 'supplier_code')
    def sanitize_string(cls, v):
        """文字列のサニタイズ"""
        if v is None:
            return v
        # HTMLタグを除去
        import re
        v = re.sub(r'<[^>]*>', '', v)
        # スクリプトタグを除去
        v = re.sub(r'<script.*?</script>', '', v, flags=re.DOTALL | re.IGNORECASE)
        return v.strip()
    
    class Config:
        extra = 'forbid'
