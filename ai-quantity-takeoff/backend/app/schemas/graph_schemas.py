
from typing import List, Optional, Dict, Any, Union
from uuid import UUID
from pydantic import BaseModel, Field

class NodeSchema(BaseModel):
    id: Union[int, UUID, str]
    x: float
    y: float
    z: float
    is_fixed: bool = False
    
    class Config:
        from_attributes = True

class EdgeSchema(BaseModel):
    id: Union[int, UUID, str]
    start_node_id: Union[int, UUID, str]
    end_node_id: Union[int, UUID, str]
    type: str # 'wall', 'beam' etc.
    properties: Dict[str, Any] = {}
    
    class Config:
        from_attributes = True

class GraphResponse(BaseModel):
    nodes: List[NodeSchema]
    edges: List[EdgeSchema]

class MoveNodeRequest(BaseModel):
    x: float
    y: float
    z: float
