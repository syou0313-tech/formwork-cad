from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from uuid import UUID

from src.api.deps import get_current_org_id, get_current_user, get_db
from src.db.session import get_db_session
from src.services.spatial_calculation_service import SpatialCalculationService
from src.db.models import BackgroundTask, TaskStatus, User
from src.worker import BackgroundWorker

router = APIRouter()


from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2

@router.post("/nudge", status_code=200)
async def apply_nudge(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    [SYNC] Applies Nudge (Snap to Grid) logic for the project.
    Snaps members to grids if within 10mm tolerance.
    """
    count = await SpatialCalculationServiceV2.apply_nudge(db, project_id)
    return {"message": "Nudge applied successfully", "snapped_count": count}


@router.post("/validate", status_code=200)
async def validate_integrity(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    [SYNC] Validates structural integrity (Sho Protocol Phase 5).
    Checks beam supports and floating members.
    """
    result = await SpatialCalculationServiceV2.validate_structural_integrity(db, project_id)
    return result


@router.post("/calculate/quantities", status_code=202)
async def calculate_quantities(
    project_id: UUID,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    [ASYNC] Calculates formwork quantities for the project.
    Returns a Task ID immediately.
    """
    try:
        # Debug Logging
        import logging
        calc_logger = logging.getLogger("calc_debug")
        if not calc_logger.handlers:
            handler = logging.FileHandler("calc_debug.log")
            formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
            handler.setFormatter(formatter)
            calc_logger.addHandler(handler)
            calc_logger.setLevel(logging.INFO)
        
        calc_logger.info(f"DEBUG: calculate_quantities request for project {project_id}")
        # Create Task Record
        task = BackgroundTask(
            name=f"Calculate Quantities for Project {project_id}",
            status=TaskStatus.PENDING
        )
        db.add(task)
        await db.commit()
        await db.refresh(task)

        # Dispatch Background Task
        background_tasks.add_task(BackgroundWorker.process_calculation_task, task.id, project_id)

        return {"task_id": task.id, "message": "Calculation started in background."}
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/tasks/{task_id}")
async def get_task_status(
    task_id: UUID,
    db: AsyncSession = Depends(get_db)
):
    """
    Check the status of a background task.
    """
    result = await db.execute(select(BackgroundTask).where(BackgroundTask.id == task_id))
    task = result.scalar_one_or_none()
    
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
        
    return {
        "id": task.id,
        "status": task.status,
        "result": task.result,
        "error": task.error,
        "created_at": task.created_at,
        "updated_at": task.updated_at
    }


@router.get("/floors/{floor_id}/net-geometries")
async def get_floor_geometries(
    floor_id: UUID,
    db: AsyncSession = Depends(get_db)
):
    """
    指定した階の部材の net_geometry (SFCGAL計算結果) を取得する。
    PolyhedralSurface は ST_Dump → ST_Collect で MultiPolygon に変換後 GeoJSON 化。
    """
    from sqlalchemy import text as sa_text

    # PolyhedralSurface → MultiPolygon → GeoJSON
    result = await db.execute(sa_text("""
        SELECT m.id,
               ST_AsGeoJSON(
                   ST_Collect(
                       ARRAY(SELECT d.geom FROM ST_Dump(m.net_geometry) d)
                   )
               ) as geojson
        FROM members m
        WHERE m.floor_id = :floor_id
          AND m.net_geometry IS NOT NULL
        GROUP BY m.id
    """), {"floor_id": floor_id})
    rows = result.fetchall()

    return {
        "geometries": [
            {
                "member_id": str(row.id),
                "geojson": row.geojson
            }
            for row in rows
            if row.geojson is not None
        ]
    }
