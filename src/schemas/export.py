from pydantic import BaseModel
from typing import List, Optional

class ExportItem(BaseModel):
    name: str
    category: str
    quantity: float
    unit: str
    unit_price: float
    amount: float
    remarks: Optional[str] = None

class ExportRequest(BaseModel):
    project_title: str
    items: List[ExportItem]
