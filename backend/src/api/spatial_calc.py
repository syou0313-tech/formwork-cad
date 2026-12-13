import logging
import os
import re
import tempfile
from pathlib import Path
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import (
    get_current_org_id,
    get_current_user,
    get_db,
    require_member_role,
    require_project_editable,
)
from src.db.models import BackgroundTask, Floor, Project, TaskStatus, User
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2

router = APIRouter()
logger = logging.getLogger(__name__)

_SINGLE_IMPORT_TASK_NAME = re.compile(
    r"ai-import-[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
_RUNNING_IMPORT_CANCEL_MESSAGE = (
    "中止しました。取込済みデータが残っている可能性があります。案件を再読込し、"
    "同じ図面を再取込せず、再計算または取込前スナップショットからの復元を行ってください。"
)
_RUNNING_CALC_CANCEL_MESSAGE = (
    "中止しました。計算結果が一部更新されている可能性があります。案件を再読込し、"
    "再計算してください。"
)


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
    [SYNC] 整合性検証のボタン: 見張り「つながり」「大梁・基礎梁の架かり方」の結果を返す（2026-11-28・決定 15 の ④）。

    戻り: items（疑い）・open（片付いていない疑いの数）・total・checks（確かめた項目）・not_checked（流せなかった見張り）・
    cleared_old_marks（旧版のボタンが付けた「Insufficient supports」の印を外した部材の数）。
    旧版は {"validated": 件数} を返し、画面は isolated_count を読んでいたので、常に「正常」と出ていた。
    旧版の印を外すので書込ルートのまま扱い、承認済み案件では 409 で止める（2026-08-03 段階4）。
    """
    from src.services.watches.integrity import check_integrity

    await _verify_project_org(db, project_id, org_id)
    project = (await db.execute(select(Project).where(Project.id == project_id))).scalar_one()
    return await check_integrity(db, project)


@router.post("/calculate/quantities", status_code=202)
async def calculate_quantities(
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
    [ASYNC] Calculates formwork quantities for the project.
    Returns a Task ID immediately.
    """
    await _verify_project_org(db, project_id, org_id)
    # 旧URLもcanonical Celery受付へ合流させる。別BackgroundTaskを作るとpartial
    # unique indexに衝突するだけでなく、別行ならworker claimも二重実行を防げない。
    from src.api.calculation import recalculate

    return await recalculate(
        project_id=project_id,
        db=db,
        current_user=current_user,
        org_id=org_id,
        _editable=_editable,
        _role=_role,
    )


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
        .execution_options(populate_existing=True)
    )).scalar_one_or_none()
    if not task:
        # 他組織のタスクは「無い」と答える（存在を漏らさない・既存 IDOR 規約と同じ）
        raise HTTPException(status_code=404, detail="Task not found")
    return task


def _known_pending_import_input(task: BackgroundTask) -> Path | None:
    """API自身が作った単一取込の一時コピーだけを返す。

    保存済み図面は別名・別パスであり、batch/classificationにもこの名前を適用しない。
    """
    if not _SINGLE_IMPORT_TASK_NAME.fullmatch(task.name or ""):
        return None
    upload_dir = (
        Path("/app/uploads")
        if os.path.exists("/app/uploads")
        else Path(tempfile.gettempdir())
    )
    return upload_dir / f"import_{task.id}.tmp"


def _terminal_cancel_response(task: BackgroundTask) -> dict[str, Any]:
    result = task.result or {}
    return {
        "id": task.id,
        "status": task.status,
        "message": "タスクは既に終了しています",
        "data_may_be_partial": bool(result.get("data_may_be_partial", False)),
        "temporary_input_removed": False,
    }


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
        # 開発用読取の保存先・再生元・人の回答は専用の権限検査を通した表示だけに限定。
        "result": (None if (task.name or "").startswith("reading-v2-") else task.result),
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
    """実行中タスクをベストエフォートで中止する。

    PENDING はワーカー取得前に状態を確定し、APIが作った既知の一時入力だけを削除する。
    RUNNING は部材置換のコミット境界を既に越えている可能性があるため、保存済みデータが
    残り得ることと、再読込後に再計算またはスナップショット復元が必要なことを返す。
    状態変更は PENDING/RUNNING の比較更新で行い、完了済み状態を上書きしない。

    自組織のタスクだけを止める（2026-08-03 段階5 是正）。
    旧実装は id だけで引いており、**他社の取込・積算を止められた**（実測）。
    """
    task = await _own_task_or_404(db, task_id, org_id)

    if task.status in (TaskStatus.COMPLETED, TaskStatus.FAILED):
        return _terminal_cancel_response(task)

    task_id_value = task.id
    # PENDING読取直後にworkerがRUNNINGをclaimする競合だけは起こり得る。
    # 最新行をpopulate_existingで読み直し、PENDING→RUNNINGの1遷移を吸収する。
    for _attempt in range(2):
        if task.status in (TaskStatus.COMPLETED, TaskStatus.FAILED):
            return _terminal_cancel_response(task)

        observed_status = task.status
        celery_task_id = (task.result or {}).get("celery_task_id")
        is_running_import = (
            observed_status == TaskStatus.RUNNING
            and (task.name or "").startswith("ai-import-")
        )
        is_running_calculation = (
            observed_status == TaskStatus.RUNNING
            and (task.name or "").startswith("Calculate Quantities for Project ")
        )
        data_may_be_partial = is_running_import or is_running_calculation
        if is_running_import:
            message = _RUNNING_IMPORT_CANCEL_MESSAGE
        elif is_running_calculation:
            message = _RUNNING_CALC_CANCEL_MESSAGE
        else:
            message = "ユーザーの操作で中止しました"
        cancellation_result = {
            **(task.result or {}),
            "progress": 100,
            "status": "cancelled",
            "message": message,
            "data_may_be_partial": data_may_be_partial,
        }
        pending_input = (
            _known_pending_import_input(task)
            if observed_status == TaskStatus.PENDING
            else None
        )

        changed = (await db.execute(
            update(BackgroundTask)
            .where(BackgroundTask.id == task_id_value)
            .where(BackgroundTask.organization_id == org_id)
            .where(BackgroundTask.status == observed_status)
            .where(BackgroundTask.status.in_((TaskStatus.PENDING, TaskStatus.RUNNING)))
            .values(
                status=TaskStatus.FAILED,
                result=cancellation_result,
                error="cancelled by user",
            )
            .returning(BackgroundTask.id)
        )).scalar_one_or_none()
        if changed is not None:
            await db.commit()
            break

        await db.rollback()
        task = await _own_task_or_404(db, task_id_value, org_id)
    else:
        # 2回とも別状態へ動いた場合は「中止済み」と偽らず、最新状態をそのまま返す。
        if task.status in (TaskStatus.COMPLETED, TaskStatus.FAILED):
            return _terminal_cancel_response(task)
        return {
            "id": task.id,
            "status": task.status,
            "message": "タスクの状態が変わったため、中止結果を再確認してください",
            "data_may_be_partial": (
                task.status == TaskStatus.RUNNING
                and (
                    (task.name or "").startswith("ai-import-")
                    or (task.name or "").startswith("Calculate Quantities for Project ")
                )
            ),
            "temporary_input_removed": False,
        }

    if celery_task_id:
        try:
            from src.celery_app import celery_app
            celery_app.control.revoke(celery_task_id, terminate=True)
        except Exception:
            logger.warning(
                f"celery revoke に失敗（DB側は中止扱いにする）: {celery_task_id}", exc_info=True)

    temporary_input_removed = False
    if pending_input is not None:
        input_path = pending_input
        try:
            input_existed = input_path.is_file()
            input_path.unlink(missing_ok=True)
            temporary_input_removed = input_existed and not input_path.exists()
        except OSError:
            logger.warning("取込一時入力の削除に失敗: %s", input_path, exc_info=True)

    return {
        "id": task_id_value,
        "status": TaskStatus.FAILED,
        "message": message,
        "data_may_be_partial": data_may_be_partial,
        "temporary_input_removed": temporary_input_removed,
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
