from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from uuid import UUID

from src.api.deps import (
    require_member_role,
    get_current_org_id,
    get_current_user,
    get_db,
    require_project_editable,
)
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
    _editable=Depends(require_project_editable),
    # 作業系ルートの役割チェック（2026-08-11）。閲覧専用ユーザーが
    # 取込・積算・undo・座標補正・タスク中止を実行できる状態だった
    _role=Depends(require_member_role)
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
    _editable=Depends(require_project_editable),
    # 作業系ルートの役割チェック（2026-08-11）。閲覧専用ユーザーが
    # 取込・積算・undo・座標補正・タスク中止を実行できる状態だった
    _role=Depends(require_member_role)
):
    """
    [SYNC] Validates structural integrity (Sho Protocol Phase 5).
    Checks beam supports and floating members.

    走査テストの EXEMPT に「整合性の検査のみ（読み取り）」と書かれていたが事実と違う。
    このルートは members.integrity_status / integrity_message を UPDATE して commit する
    （2026-08-03 段階4 実測）。書込ルートとして扱い、承認済み案件では 409 で止める。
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
    _editable=Depends(require_project_editable),
    # 作業系ルートの役割チェック（2026-08-11）。閲覧専用ユーザーが
    # 取込・積算・undo・座標補正・タスク中止を実行できる状態だった
    _role=Depends(require_member_role)
):
    """
    [ASYNC] Calculates formwork quantities for the project.
    Returns a Task ID immediately.
    """
    await _verify_project_org(db, project_id, org_id)
    try:
        # Create Task Record
        task = BackgroundTask(
            # 進捗行にも組織を刻む（2026-08-03 段階5・照会と中止のテナント境界）
            organization_id=org_id,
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


async def _own_task_or_404(
    db: AsyncSession, task_id: UUID, org_id: UUID
) -> BackgroundTask:
    """自組織のタスク行を取る（無い・他組織・組織不明はすべて 404）

    2026-08-03 段階5 是正。旧実装は id だけで引いており、
    照会（GET）も中止（cancel）も**全組織に開いていた**。
    実測: A社のトークンで B社の RUNNING タスクを 200 で FAILED にできた。
    旧コメントの「task_id は UUID 推測困難」は防御ではない
    （タスクIDは 202 応答・画面のポーリングURL・ログに出る）。

    organization_id が NULL の行（列を足す前から走っていた行で、
    名前から案件を引けなかったもの）も 404 にする。
    「誰のものか分からない行」を見せる方が危ない。
    """
    task = (await db.execute(
        select(BackgroundTask)
        .where(BackgroundTask.id == task_id)
        .where(BackgroundTask.organization_id == org_id)
    )).scalar_one_or_none()
    if not task:
        # 他組織のタスクは「無い」と答える（存在を漏らさない・既存 IDOR 規約と同じ）
        raise HTTPException(status_code=404, detail="Task not found")
    return task


@router.get("/tasks/{task_id}")
async def get_task_status(
    task_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """
    Check the status of a background task.

    自組織のタスクだけを返す（2026-08-03 段階5）。
    result には案件名・部材数・警告文が入るため、読み取りでも他社には見せない。
    """
    task = await _own_task_or_404(db, task_id, org_id)

    return {
        "id": task.id,
        "status": task.status,
        "result": task.result,
        "error": task.error,
        "created_at": task.created_at,
        "updated_at": task.updated_at
    }


@router.post("/tasks/{task_id}/cancel")
async def cancel_task(
    task_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    # 作業系ルートの役割チェック（2026-08-11）。閲覧専用ユーザーが
    # 取込・積算・undo・座標補正・タスク中止を実行できる状態だった
    _role=Depends(require_member_role)
):
    """実行中タスクの中止（WS-C・2026-07-30）

    ベストエフォート: celery revoke(terminate=True) でワーカー子プロセスを止める。
    パイプラインは業務トランザクション内で走るため、途中終了しても rollback で
    顧客データは無傷（受け入れゲートと同じ保証構造）。
    ワーカーが直前に完了していた場合は完了が勝つ競合があり得る（許容）。

    自組織のタスクだけを止める（2026-08-03 段階5 是正）。
    旧実装は id だけで引いており、**他社の取込・積算を止められた**（実測）。
    """
    task = await _own_task_or_404(db, task_id, org_id)

    if task.status in (TaskStatus.COMPLETED, TaskStatus.FAILED):
        return {"id": task.id, "status": task.status,
                "message": "タスクは既に終了しています"}

    celery_task_id = (task.result or {}).get("celery_task_id")
    if celery_task_id:
        try:
            from src.celery_app import celery_app
            celery_app.control.revoke(celery_task_id, terminate=True)
        except Exception:
            import logging
            logging.getLogger(__name__).warning(
                f"celery revoke に失敗（DB側は中止扱いにする）: {celery_task_id}", exc_info=True)

    task.status = TaskStatus.FAILED
    task.result = {
        **(task.result or {}),
        "progress": 100,
        "status": "cancelled",
        "message": "ユーザーの操作で中止しました",
    }
    task.error = "cancelled by user"
    await db.commit()
    return {"id": task.id, "status": task.status, "message": "中止しました"}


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
