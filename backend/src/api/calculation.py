"""
積算 API (認証・IDOR対策済み)
"""
from uuid import UUID
import uuid
import logging

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_org_id, get_current_user, get_db
from src.db.models import Project, User, BackgroundTask, TaskStatus
from src.db.session import async_session_maker
from src.services.calculation_service import CalculationService

logger = logging.getLogger(__name__)

router = APIRouter()

# グローバルなタスク追跡セット（asyncio.create_taskの参照を保持しGCを防ぐ）
_background_tasks: set = set()


class CalculationResult(BaseModel):
    """積算結果"""
    project_id: UUID
    total_formwork_area: float
    total_concrete_volume: float
    by_floor: dict[str, dict[str, float]]
    by_type: dict[str, dict[str, float]]
    details: list[dict]
    diff: dict | None = None


async def verify_project_access(
    db: AsyncSession,
    project_id: UUID,
    org_id: UUID
) -> Project:
    """プロジェクトへのアクセス権限を検証 (IDOR対策)"""
    import logging
    logger = logging.getLogger("calc_debug")
    logger.warning(f"DEBUG: verify_project_access pid={project_id} org={org_id}")
    
    result = await db.execute(
        select(Project)
        .where(Project.id == project_id)
        .where(Project.organization_id == org_id)
    )
    project = result.scalar_one_or_none()

    if not project:
        logger.error(f"DEBUG: Project NOT FOUND for pid={project_id} org={org_id}")
        # Check if project exists heavily
        p_check = await db.execute(select(Project).where(Project.id == project_id))
        p_any = p_check.scalar_one_or_none()
        if p_any:
             logger.error(f"DEBUG: Project exists but org mismatch! Project Org={p_any.organization_id}")
        else:
             logger.error("DEBUG: Project ID does not exist in DB at all.")
             
        raise HTTPException(status_code=404, detail="プロジェクトが見つかりません")

    return project


@router.get("/projects/{project_id}/calculation")
async def get_calculation(
    project_id: UUID,
    mode: str = "standard",
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """
    積算結果を取得（モード別）

    Query Parameters:
        mode: "standard" | "net" | "diff"
            - standard: 公共建築数量積算基準準拠（契約用）
            - net: 幾何学的実数量（施工管理・材料手配用）
            - diff: 差分分析（収益性予測用）
    """
    # IDOR対策
    await verify_project_access(db, project_id, org_id)

    result = await CalculationService.get_formwork_report(db, project_id, mode)
    result["project_id"] = str(project_id)

    return result


@router.post("/projects/{project_id}/calculation/recalc")
async def recalculate(
    project_id: UUID,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """再計算を実行 (非同期: BackgroundTasks + SSE notifications)"""
    
    # IDOR対策
    await verify_project_access(db, project_id, org_id)

    # タスクを作成
    task_name = f"Calculate Quantities for Project {project_id}"
    task_record = BackgroundTask(
        id=uuid.uuid4(),
        name=task_name,
        status=TaskStatus.PENDING,
        result={"progress": 0, "message": "Starting calculation..."},
    )
    db.add(task_record)
    await db.commit()
    await db.refresh(task_record)

    # Phase 9: Use Celery for reliable background execution
    # asyncio.create_task はリクエスト完了後にキャンセルされるため、Celeryを使用
    from src.tasks.calculation_tasks import calculate_project_geometries

    # タスクレコードのIDをCeleryタスクに渡す（完了時にステータス更新するため）
    celery_task = calculate_project_geometries.delay(str(project_id))
    
    # Celery タスクIDを結果に保存（進捗追跡用）
    task_record.result = {
        "progress": 0, 
        "message": "Celery タスク開始中...",
        "celery_task_id": celery_task.id
    }
    await db.commit()

    return {
        "message": "再計算タスクを受け付けました",
        "task_id": str(task_record.id),
        "celery_task_id": celery_task.id,
        "status": "ACCEPTED"
    }
