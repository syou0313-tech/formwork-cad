from pydantic import BaseModel, Field
from typing import Optional, List, Literal
from datetime import date
from uuid import UUID

# --- Enums ---
CostCategory = Literal['material', 'labor', 'expense', 'compound']

# --- Cost Item ---
class CostItemBase(BaseModel):
    code: str
    name: str
    unit: str
    category: CostCategory
    description: Optional[str] = None

class CostItemCreate(CostItemBase):
    pass

class CostItem(CostItemBase):
    id: UUID
    created_at: str
    updated_at: str

    class Config:
        from_attributes = True

# --- Cost Price ---
class CostPriceBase(BaseModel):
    item_id: UUID
    price: float
    currency: str = 'JPY'
    valid_from: date
    valid_to: Optional[date] = None
    source: Optional[str] = None

class CostPriceCreate(CostPriceBase):
    pass

class CostPrice(CostPriceBase):
    id: UUID
    created_at: str

# --- Daika Composition ---
class DaikaCompositionBase(BaseModel):
    parent_item_id: UUID
    child_item_id: UUID
    quantity: float
    formula: Optional[str] = None
    note: Optional[str] = None

class DaikaCompositionCreate(DaikaCompositionBase):
    pass

class DaikaComposition(DaikaCompositionBase):
    id: UUID
    created_at: str

    # Optional: Expand child info
    child_item: Optional[CostItem] = None
