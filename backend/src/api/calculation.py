"""
積算 API (認証・IDOR対策済み)
"""
import logging
import uuid
from datetime import datetime, timedelta, timezone
from uuid import UUID
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import case, select, update
from sqlalchemy import delete as sa_delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import (
    get_current_org_id,
    get_current_user,
    get_db,
    require_member_role,
    require_project_editable,
)
from src.db.models import BackgroundTask, Project, TaskStatus, User
from src.services.calculation_service import CalculationService
from src.services.bottom_formwork import BottomFormworkResponse
from src.services.quantity_read_service import QuantityReadService
from src.services.calculation_staleness import stale_export_warning

logger = logging.getLogger(__name__)

router = APIRouter()

# DBへPENDINGをcommitした直後にAPIが停止すると、brokerへpublishされない行を永久に
# 再利用してしまう。15分は通常のbroker handoff（秒単位）より十分長く、混雑時の
# 誤失効を抑えつつ人が再試行できる上限。遅れて届いた旧messageはFAILED行をclaim
# できないため、business処理は新旧どちらか一方だけになる。
PENDING_CALCULATION_DISPATCH_TTL = timedelta(minutes=15)
STALE_DISPATCH_ERROR_CODE = "E_TASK_DISPATCH_STALE"


class CalculationDetailItem(BaseModel):
    id: str
    name: str
    type: str
    floor_name: str
    formwork_area: float
    concrete_volume: float
    effective_area: float | None = None
    # provisional: 見送りの理由が残るが、今の値で仮に計算して合計に入れた部材（確定ではない・2026-11-29 板 T-X0）
    calculation_status: Literal["calculated", "provisional", "excluded"] = "calculated"
    missing_fields: list[str] = Field(default_factory=list)
    calculation_errors: list[str] = Field(default_factory=list)
    provisional_reasons: list[str] = Field(default_factory=list)
    input_status: dict | None = None
    area_source: str | None = None


    quantity_notes: list[str] = Field(default_factory=list)

class CalculationCompletion(BaseModel):
    status: Literal["complete", "partial"]
    calculated_count: int
    excluded_count: int
    unconfirmed_count: int
    provisional_count: int = 0
    drawing_coverage: dict | None = None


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
    completion: CalculationCompletion | None = None


class RecalcResponse(BaseModel):
    message: str
    task_id: str
    celery_task_id: str | None
    status: str


async def _find_active_calculation_task(
    db: AsyncSession,
    *,
    organization_id: UUID,
    task_name: str,
) -> BackgroundTask | None:
    """同じ組織・案件で受付済みの積算taskを完全名一致で返す。"""
    return (await db.execute(
        select(BackgroundTask)
        .where(BackgroundTask.organization_id == organization_id)
        .where(BackgroundTask.name == task_name)
        .where(BackgroundTask.status.in_([TaskStatus.PENDING, TaskStatus.RUNNING]))
        .order_by(
            case((BackgroundTask.status == TaskStatus.RUNNING, 0), else_=1),
            BackgroundTask.created_at,
            BackgroundTask.id,
        )
        .limit(1)
        .execution_options(populate_existing=True)
    )).scalar_one_or_none()


def _active_calculation_response(task: BackgroundTask) -> dict:
    result = task.result if isinstance(task.result, dict) else {}
    celery_task_id = result.get("celery_task_id")
    return {
        "message": "受付済みの再計算タスクを監視します",
        "task_id": str(task.id),
        "celery_task_id": (
            str(celery_task_id) if celery_task_id is not None else None
        ),
        "status": task.status.value,
    }


async def _reusable_active_calculation_task(
    db: AsyncSession,
    *,
    organization_id: UUID,
    task_name: str,
    now: datetime | None = None,
) -> BackgroundTask | None:
    """RUNNING/fresh PENDINGを再利用し、期限切れPENDINGをCASで終端する。"""
    active_task = await _find_active_calculation_task(
        db,
        organization_id=organization_id,
        task_name=task_name,
    )
    if active_task is None or active_task.status == TaskStatus.RUNNING:
        return active_task

    cutoff = (now or datetime.now(timezone.utc)) - PENDING_CALCULATION_DISPATCH_TTL
    if active_task.created_at is None or active_task.created_at > cutoff:
        return active_task

    stale_message = (
        "積算タスクが受付後15分を超えてもworkerに取得されませんでした。"
        "publish結果が不明なため古い受付を終了し、再受付してください"
    )
    previous_result = (
        dict(active_task.result) if isinstance(active_task.result, dict) else {}
    )
    try:
        stale_id = (await db.execute(
            update(BackgroundTask)
            .where(BackgroundTask.id == active_task.id)
            .where(BackgroundTask.organization_id == organization_id)
            .where(BackgroundTask.status == TaskStatus.PENDING)
            .where(BackgroundTask.created_at <= cutoff)
            .values(
                status=TaskStatus.FAILED,
                error=stale_message,
                result={
                    **previous_result,
                    "progress": 0,
                    "status": "failed",
                    "message": stale_message,
                    "error_code": STALE_DISPATCH_ERROR_CODE,
                },
            )
            .returning(BackgroundTask.id)
            .execution_options(synchronize_session=False)
        )).scalar_one_or_none()
        await db.commit()
    except Exception as cas_error:
        # REPEATABLE READでは初回SELECT後にworkerがclaimすると、0-rowではなく
        # serialization failureになる。aborted snapshotを捨てて現在状態を読む。
        await db.rollback()
        current = await _find_active_calculation_task(
            db,
            organization_id=organization_id,
            task_name=task_name,
        )
        current_cutoff = (
            (now or datetime.now(timezone.utc))
            - PENDING_CALCULATION_DISPATCH_TTL
        )
        if (
            current is None
            or current.status == TaskStatus.RUNNING
            or current.created_at is None
            or current.created_at > current_cutoff
        ):
            return current
        # 同じexpired PENDINGのままならDB障害を「再利用成功」へ丸めない。
        raise cas_error
    if stale_id is not None:
        return None

    # worker claimまたは別requestの失効CASが先行した。fresh transactionで勝者を返す。
    return await _find_active_calculation_task(
        db,
        organization_id=organization_id,
        task_name=task_name,
    )


async def _resolve_calculation_dispatch_failure(
    db: AsyncSession,
    *,
    task_id: UUID,
    organization_id: UUID,
    celery_task_id: str,
    exc: Exception,
) -> tuple[bool, TaskStatus | None]:
    """publish例外時、未取得の自組織タスクだけをFAILEDへ終端する。

    brokerがメッセージを受理した後に応答だけ失われる場合がある。workerが既に
    RUNNING/COMPLETEDへ進めた行は上書きせず、現在状態を呼び出し元へ返す。
    """
    try:
        failed_id = (await db.execute(
            update(BackgroundTask)
            .where(BackgroundTask.id == task_id)
            .where(BackgroundTask.organization_id == organization_id)
            .where(BackgroundTask.status == TaskStatus.PENDING)
            .values(
                status=TaskStatus.FAILED,
                error=str(exc),
                result={
                    "progress": 0,
                    "status": "failed",
                    "message": (
                        "積算タスクをキューへ投入できませんでした。"
                        "時間を置いて再実行してください"
                    ),
                    "error_code": "E_TASK_DISPATCH",
                    "celery_task_id": celery_task_id,
                },
            )
            .returning(BackgroundTask.id)
            .execution_options(synchronize_session=False)
        )).scalar_one_or_none()
        await db.commit()
        if failed_id is not None:
            return True, TaskStatus.FAILED
    except Exception:
        # workerのclaimと同時ならREPEATABLE READのserialization failureも起こり得る。
        # transactionを張り直して、下で確定済みの現在状態を読み直す。
        logger.warning(
            "積算タスクのpublish失敗CASを確定できませんでした。状態を再確認します",
            exc_info=True,
        )
        try:
            await db.rollback()
        except Exception:
            logger.warning("積算タスク状態確認前のrollbackに失敗しました", exc_info=True)

    try:
        current_status = (await db.execute(
            select(BackgroundTask.status)
            .where(BackgroundTask.id == task_id)
            .where(BackgroundTask.organization_id == organization_id)
        )).scalar_one_or_none()
    except Exception:
        logger.warning("積算タスクの現在状態を確認できませんでした", exc_info=True)
        try:
            await db.rollback()
        except Exception:
            logger.warning("積算タスク状態確認後のrollbackに失敗しました", exc_info=True)
        return False, None
    return False, current_status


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
        logger.warning(
            "project access denied",
            extra={"project_id": str(project_id), "org_id": str(org_id)},
        )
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


@router.get("/projects/{project_id}/quantities/bottom-formwork", response_model=BottomFormworkResponse)
async def get_bottom_formwork(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    project = await verify_project_access(db, project_id, org_id)
    warning = stale_export_warning(project)
    result = await QuantityReadService.read_bottom_formwork(db, project_id, stale=bool(warning))
    result['stale_warning'] = warning
    from src.services.drawing_coverage_review import project_drawing_coverage, apply_coverage_completion
    coverage = await project_drawing_coverage(db, project)
    completion = apply_coverage_completion({"status": "complete"}, coverage)
    if "drawing_coverage" in completion:
        result["drawing_coverage"] = completion["drawing_coverage"]
    if completion["status"] == "partial":
        result["summary"]["total_area_m2"] = None
        for floor in result["by_floor"]:
            floor["total_area_m2"] = None
    return result


@router.get("/projects/{project_id}/takeoff-review")
async def get_takeoff_review(
    project_id: UUID,
    response: Response,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """全階の拾い確認。原図の再展開・再計算・確認状態や履歴の書き込みは行わない。"""
    project = await verify_project_access(db, project_id, org_id)
    response.headers["Cache-Control"] = "private, no-store"
    return await CalculationService.calculate_project_formwork(
        db, project_id, save_history=False, review_project=project,
    )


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


@router.post(
    "/projects/{project_id}/calculation/recalc",
    response_model=RecalcResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def recalculate(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_project_editable),
    # 作業系ルートの役割チェック（2026-08-11）。閲覧専用ユーザーが
    # 取込・積算・undo・座標補正・タスク中止を実行できる状態だった
    _role=Depends(require_member_role)
):
    """再計算をCeleryへ投入し、追跡用IDを返す。"""

    # IDOR対策
    await verify_project_access(db, project_id, org_id)

    task_name = f"Calculate Quantities for Project {project_id}"
    active_task = await _reusable_active_calculation_task(
        db,
        organization_id=org_id,
        task_name=task_name,
    )
    if active_task is not None:
        return _active_calculation_response(active_task)

    # Celery IDはpublish前に採番してDBへ保存する。publish成功後に書き戻す設計だと、
    # APIプロセス停止・応答喪失時に「動いているが追跡IDがない」行が残る。
    celery_task_id = str(uuid.uuid4())
    task_record = BackgroundTask(
        id=uuid.uuid4(),
        # 進捗行にも組織を刻む（2026-08-03 段階5）。無いと照会・中止が
        # 全組織に開く（実測で他社タスクを中止できた）
        organization_id=org_id,
        name=task_name,
        status=TaskStatus.PENDING,
        result={
            "progress": 0,
            "message": "キュー投入待ち",
            "celery_task_id": celery_task_id,
        },
    )
    # rollbackはORMインスタンスをexpireするため、best-effort snapshot失敗後も
    # DBアクセスなしで使えるよう不変IDを先に退避する。
    task_record_id = task_record.id
    db.add(task_record)
    try:
        await db.commit()
    except IntegrityError as insert_error:
        # 並行requestがprecheckを同時に通ってもpartial unique indexが1行だけを
        # 勝者にする。loserはaborted transactionを戻し、勝者の既知IDへ合流する。
        await db.rollback()
        active_task = await _find_active_calculation_task(
            db,
            organization_id=org_id,
            task_name=task_name,
        )
        if active_task is not None:
            return _active_calculation_response(active_task)
        logger.error(
            "積算taskの一意制約競合後に勝者を確認できませんでした",
            exc_info=True,
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="受付済み積算タスクの状態を確認できません。再度確認してください",
        ) from insert_error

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
        await db.flush()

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
            await db.execute(sa_delete(Snapshot).where(Snapshot.id.in_(old_autos)))
        # SELECTだけでもREPEATABLE READのtransactionが始まる。publish前に必ず閉じ、
        # 応答喪失時のworker状態を新しいtransactionから読み直せるようにする。
        await db.commit()
    except Exception as snap_err:
        try:
            await db.rollback()
        except Exception:
            logger.warning("自動スナップショット失敗後のrollbackに失敗しました", exc_info=True)
        logger.warning(
            "自動スナップショット保存に失敗（計算は継続）: %s",
            snap_err,
        )

    # Phase 9: Use Celery for reliable background execution
    # asyncio.create_task はリクエスト完了後にキャンセルされるため、Celeryを使用
    from src.tasks.calculation_tasks import calculate_project_geometries

    try:
        # task_record_id を渡して更新対象を ID で厳密化する。
        # 既知のCelery IDを使うため、publish成功後のDB書き戻しは不要。
        calculate_project_geometries.apply_async(
            args=(str(project_id),),
            kwargs={"task_record_id": str(task_record_id)},
            task_id=celery_task_id,
        )
    except Exception as exc:
        failed_by_api, current_status = await _resolve_calculation_dispatch_failure(
            db,
            task_id=task_record_id,
            organization_id=org_id,
            celery_task_id=celery_task_id,
            exc=exc,
        )
        if failed_by_api:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="積算キューを利用できません。時間を置いて再実行してください",
            ) from exc

        if current_status in (TaskStatus.RUNNING, TaskStatus.COMPLETED):
            return {
                "message": "再計算タスクをバックグラウンドで開始しました",
                "task_id": str(task_record_id),
                "celery_task_id": celery_task_id,
                "status": current_status.value,
            }

        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="積算キューの状態を確認できません。タスク履歴を確認してください",
        ) from exc

    return {
        "message": "再計算タスクを受け付けました",
        "task_id": str(task_record_id),
        "celery_task_id": celery_task_id,
        "status": "ACCEPTED",
    }
