from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from uuid import UUID
from typing import List, Any

from app.db.database import get_db # Legacy import for DB session
from src.adapters.gateways.postgres_geometry_gateway import PostgresGeometryGateway
from src.usecases.queries.calculate_deduction import CalculateDeductionUseCase

router = APIRouter()

@router.get("/projects/{project_id}/spatial/deductions", tags=["Geometry V2"])
async def get_deductions(
    project_id: UUID, 
    floor: str = Query(..., description="Target floor (e.g. 2F)"),
    target_type: str = Query(..., description="Target element type (slab, wall)"),
    db: AsyncSession = Depends(get_db)
):
    """
    [New Architecture] Get geometry with deductions applied (PostGIS).
    Returns GeoJSON FeatureCollection format.
    """
    try:
        gateway = PostgresGeometryGateway(db)
        usecase = CalculateDeductionUseCase(gateway)
        result = await usecase.execute(project_id, floor, target_type)
        
        return {
            "type": "FeatureCollection",
            "features": result
        }
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))
