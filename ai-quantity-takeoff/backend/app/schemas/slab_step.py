from pydantic import BaseModel, Field, validator
from typing import Optional, List, Dict, Any
from uuid import UUID
from datetime import datetime
# ジオメトリの扱いをどうするか確認が必要だが、一旦DictかStrで受け取る想定
# 既存のschemas/spatial.py を見て合わせるのがベストだが、ここでは汎用的に書く

class SlabStepCreate(BaseModel):
    project_id: UUID
    parent_slab_id: int
    geometry: Dict[str, Any] = Field(..., description="GeoJSON Polygon geometry")
    step_type: str = Field(..., description="'depression' or 'raise'")
    vertical_offset_mm: float
    description: Optional[str] = None
    
    # 積算結果は作成時には計算されるので必須ではないが、
    # ユーザーが指定する場合もありうる？ 基本はBackendで計算。

class SlabStepResponse(BaseModel):
    id: int
    project_id: UUID
    parent_slab_id: int
    geometry: Dict[str, Any]
    step_type: str
    vertical_offset_mm: float
    
    perimeter_length_mm: Optional[float]
    contact_length_mm: Optional[float]
    effective_perimeter_length_mm: Optional[float]
    side_formwork_area_sqm: Optional[float]
    
    description: Optional[str]
    created_at: datetime
    updated_at: datetime

    class Config:
        orm_mode = True
