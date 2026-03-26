from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from uuid import UUID
from typing import List, Dict, Any, Optional
from pydantic import BaseModel

from app.db.database import get_db
from app.services.graph_service import GraphService
from app.models.spatial_graph import SpatialNode, SpatialEdge

router = APIRouter()

# --- Schemas ---
# (Defining here for simplicity as per plan, or could be in schemas/graph_schemas.py)
class NodeResponse(BaseModel):
    id: UUID
    x: float
    y: float
    z: float
    is_fixed: bool
    floor: Optional[str] = None

class EdgeResponse(BaseModel):
    id: UUID
    start_node_id: UUID
    end_node_id: UUID
    type: str
    properties: Dict[str, Any]

class GraphResponse(BaseModel):
    nodes: List[NodeResponse]
    edges: List[EdgeResponse]

class MoveNodeRequest(BaseModel):
    x: float
    y: float
    z: float

# --- Endpoints ---

@router.get("/projects/{project_id}/graph", response_model=GraphResponse)
async def get_project_graph(
    project_id: UUID, 
    db: AsyncSession = Depends(get_db)
):
    """
    プロジェクトの空間グラフ（ノード・エッジ）を取得する
    """
    try:
        service = GraphService(db)
        nodes, edges = await service.get_project_graph(project_id)
        
        # Explicitly debug log
        print(f"[DEBUG] get_project_graph: Found {len(nodes)} nodes, {len(edges)} edges")

        return GraphResponse(
            nodes=[NodeResponse(
                id=n.id, x=n.x, y=n.y, z=n.z, is_fixed=n.is_fixed, floor=n.floor
            ) for n in nodes],
            edges=[EdgeResponse(
                id=e.id, 
                start_node_id=e.start_node_id, 
                end_node_id=e.end_node_id, 
                type=str(e.type), # Explicit cast for safety
                properties=e.properties or {}
            ) for e in edges]
        )
    except Exception as e:
        import traceback
        traceback.print_exc()
        print(f"[ERROR] get_project_graph failed: {e}")
        raise e

@router.post("/nodes/{node_id}/move", response_model=NodeResponse)
async def move_node(
    node_id: UUID, 
    req: MoveNodeRequest, 
    db: AsyncSession = Depends(get_db)
):
    """
    ノードを移動し、接続されたエッジを更新する（パラメトリック編集）
    """
    service = GraphService(db)
    try:
        await service.move_node(node_id, req.x, req.y, req.z)
        await db.commit()
        
        # Return updated node
        node = await db.get(SpatialNode, node_id)
        if not node:
             raise HTTPException(status_code=404, detail="Node not found after move")

        return NodeResponse(
            id=node.id, x=node.x, y=node.y, z=node.z, is_fixed=node.is_fixed, floor=node.floor
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
