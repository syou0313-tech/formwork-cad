from typing import Optional, Any, Dict
from uuid import UUID
from datetime import datetime
from pydantic import BaseModel, Field

# --- Projects ---

class ProjectBase(BaseModel):
    name: str = Field(..., min_length=1)
    description: Optional[str] = None
    status: Optional[str] = 'draft'
    settings: Optional[Dict[str, Any]] = None

class ProjectCreate(ProjectBase):
    pass

class ProjectUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    status: Optional[str] = None

class Project(ProjectBase):
    id: UUID
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True

class ProjectResponse(Project):
    thumbnail: Optional[str] = None # Base64 data URL or path

# --- Drawings ---

class DrawingBase(BaseModel):
    filename: str
    scale: float = 1.0

class DrawingCreate(DrawingBase):
    project_id: UUID
    storage_path: str

class Drawing(DrawingBase):
    id: UUID
    project_id: UUID
    storage_path: str
    created_at: datetime

    class Config:
        from_attributes = True

# --- Annotations ---

class AnnotationBase(BaseModel):
    type: Optional[str] = None
    data: Dict[str, Any] # JSONB data
    layer_name: Optional[str] = 'default'
    confidence: Optional[float] = None

class AnnotationCreate(AnnotationBase):
    drawing_id: UUID

class Annotation(AnnotationBase):
    id: UUID
    drawing_id: UUID
    created_at: datetime


    class Config:
        from_attributes = True

# --- Estimation Items ---

class EstimationItemBase(BaseModel):
    code: Optional[str] = None
    name: str = Field(..., min_length=1)
    unit: str
    quantity: float = 0.0
    unit_price: float = 0.0
    material_cost: float = 0.0
    labor_cost: float = 0.0
    expense_cost: float = 0.0
    is_compound: bool = False
    source_id: Optional[str] = None
    is_locked: bool = False
    shape_type: Optional[str] = None
    shape_data: Optional[Any] = None # JSON data

class EstimationItemCreate(EstimationItemBase):
    id: Optional[UUID] = None
    project_id: UUID
    parent_id: Optional[UUID] = None

class EstimationItemUpdate(BaseModel):
    code: Optional[str] = None
    name: Optional[str] = None
    unit: Optional[str] = None
    quantity: Optional[float] = None
    unit_price: Optional[float] = None
    material_cost: Optional[float] = None
    labor_cost: Optional[float] = None
    expense_cost: Optional[float] = None
    is_compound: Optional[bool] = None
    parent_id: Optional[UUID] = None
    source_id: Optional[str] = None
    is_locked: Optional[bool] = None

class EstimationItem(EstimationItemBase):
    id: UUID
    project_id: UUID
    parent_id: Optional[UUID] = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True
