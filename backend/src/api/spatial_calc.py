from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from uuid import UUID

from src.api.deps import get_current_org_id, get_current_user, get_db
from src.db.models import BackgroundTask, Floor, Project, TaskStatus, User
from src.worker import BackgroundWorker

router = APIRouter()


from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2


async def _verify_project_org(db: AsyncSession, project_id: UUID, org_id: UUID) -> None:
    """プロジェクトの組織所属を検証（IDOR対策）"""
    result = await db.execute(
        select(Project.id)
        .where(Project.id == project_id, Project.organization_id == org_id)
    )
    if result.scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="Project not found")


async def _verify_floor_org(db: AsyncSession, floor_id: UUID, org_id: UUID) -> None:
    """階の組織所属を検証（IDOR対策）"""
    result = await db.execute(
        select(Floor.id)
        .join(Project, Floor.project_id == Project.id)
        .where(Floor.id == floor_id, Project.organization_id == org_id)
    )
    if result.scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="Floor not found")


@router.post("/nudge", status_code=200)
async def apply_nudge(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """
    [SYNC] Applies Nudge (Snap to Grid) logic for the project.
    Snaps members to grids if within 10mm tolerance.
    """
    await _verify_project_org(db, project_id, org_id)
    count = await SpatialCalculationServiceV2.apply_nudge(db, project_id)
    return {"message": "Nudge applied successfully", "snapped_count": count}


@router.post("/validate", status_code=200)
async def validate_integrity(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """
    [SYNC] Validates structural integrity (Sho Protocol Phase 5).
    Checks beam supports and floating members.
    """
    await _verify_project_org(db, project_id, org_id)
    result = await SpatialCalculationServiceV2.validate_structural_integrity(db, project_id)
    return result


@router.post("/calculate/quantities", status_code=202)
async def calculate_quantities(
    project_id: UUID,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """
    [ASYNC] Calculates formwork quantities for the project.
    Returns a Task ID immediately.
    """
    await _verify_project_org(db, project_id, org_id)
    try:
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
        import logging
        logging.getLogger(__name__).exception(f"calculate_quantities failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/tasks/{task_id}")
async def get_task_status(
    task_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Check the status of a background task.

    注: BackgroundTask に organization_id が無いためテナント単位の絞り込みは
    現状不可（task_id は UUID 推測困難で読み取り専用）。認証必須化のみ実施。
    モデルに organization_id を追加したら org 照合を入れること。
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
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """
    指定した階の部材の net_geometry (SFCGAL計算結果) を取得する。
    PolyhedralSurface は ST_Dump → ST_Collect で MultiPolygon に変換後 GeoJSON 化。
    """
    from sqlalchemy import text as sa_text

    await _verify_floor_org(db, floor_id, org_id)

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
          AND COALESCE(m.is_deleted, false) = false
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
