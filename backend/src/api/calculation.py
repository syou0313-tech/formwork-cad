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

from src.api.deps import (
    require_member_role,
    get_current_org_id,
    get_current_user,
    get_db,
    require_project_editable,
)
from src.db.models import Project, User, BackgroundTask, TaskStatus
from src.db.session import async_session_maker
from src.services.calculation_service import CalculationService

logger = logging.getLogger(__name__)

router = APIRouter()

# グローバルなタスク追跡セット（asyncio.create_taskの参照を保持しGCを防ぐ）
_background_tasks: set = set()


class CalculationDetailItem(BaseModel):
    id: str
    name: str
    type: str
    floor_name: str
    formwork_area: float
    concrete_volume: float
    effective_area: float | None = None


class CalculationResult(BaseModel):
    """積算結果"""
    project_id: str
    mode: str = "standard"
    total_formwork_area: float
    total_concrete_volume: float
    by_floor: dict[str, dict[str, float]]
    by_type: dict[str, dict[str, float]]
    details: list[CalculationDetailItem]
    diff: dict | None = None


class RecalcResponse(BaseModel):
    message: str
    task_id: str
    celery_task_id: str
    status: str


async def verify_project_access(
    db: AsyncSession,
    project_id: UUID,
    org_id: UUID
) -> Project:
    """プロジェクトへのアクセス権限を検証 (IDOR対策)"""
    result = await db.execute(
        select(Project)
        .where(Project.id == project_id)
        .where(Project.organization_id == org_id)
    )
    project = result.scalar_one_or_none()

    if not project:
        logger.warning("project access denied", extra={"project_id": str(project_id), "org_id": str(org_id)})
        raise HTTPException(status_code=404, detail="プロジェクトが見つかりません")

    return project


def _known_task_names(project_id: UUID) -> list[str]:
    """この案件の走行中タスクとして数える既知タスク名（S10・2026-08-07）

    **完全一致の列挙**にする（LIKE 禁止＝S2 の教訓: name-LIKE は無関係の行に
    一致して取込記録を破壊した）。新しいタスク種を作ったらここに足す。
    正典: import_routes.py（ai-import / ai-import-batch / ai-classify）・
    calculation.py / spatial_calc.py（Calculate Quantities for Project）
    """
    return [
        f"ai-import-{project_id}",
        f"ai-import-batch-{project_id}",
        f"ai-classify-{project_id}",
        f"Calculate Quantities for Project {project_id}",
    ]


_TASK_KIND_BY_PREFIX = [
    ("ai-import-batch-", "import_batch"),
    ("ai-import-", "import"),
    ("ai-classify-", "classify"),
    ("Calculate Quantities", "calculation"),
]


def _task_kind(name: str) -> str:
    for prefix, kind in _TASK_KIND_BY_PREFIX:
        if name.startswith(prefix):
            return kind
    return "other"


@router.get("/projects/{project_id}/tasks/active")
async def list_active_tasks(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """この案件の走行中タスク一覧（S10: 発見と中止の到達性）

    進捗カードの復帰が sessionStorage 頼みだと、別タブ・別ブラウザ・別PCからは
    走行中の取込・積算が**見えず、中止にも到達できない**。サーバの事実
    （background_tasks の PENDING/RUNNING 行）を正典として返す。
    読み取り専用・org-scoped。
    """
    await verify_project_access(db, project_id, org_id)
    rows = (await db.execute(
        select(BackgroundTask)
        .where(BackgroundTask.organization_id == org_id)
        .where(BackgroundTask.name.in_(_known_task_names(project_id)))
        .where(BackgroundTask.status.in_(
            [TaskStatus.PENDING, TaskStatus.RUNNING]))
        .order_by(BackgroundTask.created_at.desc())
    )).scalars().all()
    return {
        "total": len(rows),
        "tasks": [{
            "id": t.id,
            "name": t.name,
            "kind": _task_kind(t.name or ""),
            "status": t.status.value if hasattr(t.status, "value") else t.status,
            "result": t.result,
            "created_at": t.created_at,
            "updated_at": t.updated_at,
        } for t in rows],
    }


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


@router.post("/projects/{project_id}/calculation/recalc", response_model=RecalcResponse)
async def recalculate(
    project_id: UUID,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_project_editable),
    # 作業系ルートの役割チェック（2026-08-11）。閲覧専用ユーザーが
    # 取込・積算・undo・座標補正・タスク中止を実行できる状態だった
    _role=Depends(require_member_role)
):
    """再計算を実行 (非同期: BackgroundTasks + SSE notifications)"""
    
    # IDOR対策
    await verify_project_access(db, project_id, org_id)

    # タスクを作成
    task_name = f"Calculate Quantities for Project {project_id}"
    task_record = BackgroundTask(
        id=uuid.uuid4(),
        # 進捗行にも組織を刻む（2026-08-03 段階5）。無いと照会・中止が
        # 全組織に開く（実測で他社タスクを中止できた）
        organization_id=org_id,
        name=task_name,
        status=TaskStatus.PENDING,
        result={"progress": 0, "message": "Starting calculation..."},
    )
    db.add(task_record)
    await db.commit()
    await db.refresh(task_record)

    # S2-7: 計算前にスナップショットを自動保存（完全版・SnapshotService 一元管理）
    try:
        from src.db.models import Snapshot
        from src.services.snapshot_service import SnapshotService

        snapshot_data = await SnapshotService.build_project_data(db, project_id)
        auto_snapshot = Snapshot(
            project_id=project_id,
            name="自動保存 (再計算前)",
            description="再計算実行前の自動スナップショット",
            data=snapshot_data,
        )
        db.add(auto_snapshot)
        await db.commit()

        # 自動保存の世代上限: 同名の古い自動保存を5世代だけ残して削除
        # （無限蓄積で人間が付けた復元ポイントが探せなくなるのを防ぐ）
        AUTO_SNAPSHOT_KEEP = 5
        old_autos = (await db.execute(
            select(Snapshot.id)
            .where(
                Snapshot.project_id == project_id,
                Snapshot.name == "自動保存 (再計算前)",
            )
            .order_by(Snapshot.created_at.desc())
            .offset(AUTO_SNAPSHOT_KEEP)
        )).scalars().all()
        if old_autos:
            from sqlalchemy import delete as sa_delete
            await db.execute(sa_delete(Snapshot).where(Snapshot.id.in_(old_autos)))
            await db.commit()
    except Exception as snap_err:
        logger.warning(f"自動スナップショット保存に失敗（計算は継続）: {snap_err}")

    # Phase 9: Use Celery for reliable background execution
    # asyncio.create_task はリクエスト完了後にキャンセルされるため、Celeryを使用
    from src.tasks.calculation_tasks import calculate_project_geometries

    # タスクレコードのIDをCeleryタスクに渡す（完了時にステータス更新するため）
    # task_record_id を渡して更新対象を ID で厳密化（旧 name-LIKE は別系統タスクと相互汚染）
    celery_task = calculate_project_geometries.delay(
        str(project_id), task_record_id=str(task_record.id)
    )
    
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
