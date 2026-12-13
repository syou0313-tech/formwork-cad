"""既存の図面取込・確認事項から使う、開発用の柱1本の接続口。"""

from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import (
    _reject_if_approved, get_current_org_id, get_db, require_member_role, require_project_editable,
)
from src.api.export import require_export_permission
from src.api.import_routes import _resolve_dispatch_failure
from src.config import settings
from src.core.exceptions import AppError
from src.db.models import BackgroundTask, Drawing, Floor, Member, Project, TaskStatus, User
from src.services.harness_v2 import ui_pilot
from src.services.harness_v2.s11_reports import render_report
from src.tasks.reading_v2_pilot_tasks import run_pilot_task

router = APIRouter(prefix="/projects/{project_id}/reading-v2-pilot")
ACTIVE = (TaskStatus.PENDING, TaskStatus.RUNNING)


class ReadingSummaryNotReady(AppError):
    def __init__(self, message: str):
        super().__init__(message, code="READING_SUMMARY_NOT_READY", status_code=409)


class StartRequest(BaseModel):
    drawing_id: UUID
    floor_id: UUID


class CalculateRequest(BaseModel):
    revision: int = Field(ge=1)


async def _project(db, project_id, org_id, *, write=False, saved=False):
    enabled = ui_pilot.saved_enabled if saved else ui_pilot.enabled
    if not enabled(project_id):
        raise HTTPException(404, "この案件では開発用の読み取りを使えません")
    query = select(Project).where(Project.id == project_id, Project.organization_id == org_id)
    if write:
        query = query.with_for_update().execution_options(populate_existing=True)
    project = (await db.scalars(query)).one_or_none()
    if not project:
        raise HTTPException(404, "案件が見つかりません")
    if write:
        # 承認と競合した時も行ロック取得後の状態で判定する。
        _reject_if_approved(project)
    member = await db.scalar(select(Member.id).join(Floor, Member.floor_id == Floor.id)
                             .where(Floor.project_id == project_id).limit(1))
    if member is not None:
        raise HTTPException(409, "部材が登録されていない開発用案件でお試しください")
    return project


async def _latest(db, org_id, name):
    return await db.scalar(select(BackgroundTask).where(
        BackgroundTask.organization_id == org_id, BackgroundTask.name == name,
    ).order_by(BackgroundTask.created_at.desc(), BackgroundTask.id.desc()).limit(1))


def _job(task):
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=settings.TASK_RECOVERY_STALE_SECONDS)
    return {"task_id": task.id, "status": task.status, "message": (task.result or {}).get("message"),
            "stalled": task.status in ACTIVE and task.updated_at < cutoff}


async def _dispatch(db, org_id, name, project_id, *, result=None, worker=None, **inputs):
    celery_id = str(uuid4())
    task = BackgroundTask(name=name, organization_id=org_id, status=TaskStatus.PENDING, result={
        "reading_v2_pilot": True, "progress": 0, "phase": "START", "message": "処理を待っています",
        "celery_task_id": celery_id, **(result or {}),
    })
    db.add(task)
    await db.flush()
    task_id = task.id
    await db.commit()
    try:
        worker = worker or run_pilot_task
        worker.apply_async(args=(str(task_id), str(project_id)), kwargs=inputs, task_id=celery_id)
    except Exception as exc:
        message = "処理を開始できませんでした。時間をおいてもう一度お試しください"
        failed, status = await _resolve_dispatch_failure(
            db, task_id=task_id, organization_id=org_id, celery_task_id=celery_id,
            exc=exc, message=message, result_extra={"reading_v2_pilot": True},
        )
        if failed or status not in (TaskStatus.RUNNING, TaskStatus.COMPLETED):
            raise HTTPException(503, message) from exc
        return {"task_id": task_id, "status": status}
    return {"task_id": task_id, "status": TaskStatus.PENDING}


async def _candidate(db, org_id, project_id):
    task = await _latest(db, org_id, f"{ui_pilot.READ_TASK_PREFIX}{project_id}")
    if not task or task.status != TaskStatus.COMPLETED:
        raise ReadingSummaryNotReady("図面取込から開発用の読み取りを済ませてください")
    pilot = task.result["pilot"]
    digest = await db.scalar(select(Drawing.content_sha256).where(
        Drawing.id == UUID(pilot["drawing_id"]), Drawing.project_id == project_id,
    ))
    if digest != pilot["sha256"]:
        raise HTTPException(409, "根拠の図面を確認できません。図面取込を確かめてください")
    return task, pilot


@router.get("")
async def get_status(project_id: UUID, db: AsyncSession = Depends(get_db), org_id: UUID = Depends(get_current_org_id)):
    await _project(db, project_id, org_id)
    task = await _latest(db, org_id, f"{ui_pilot.READ_TASK_PREFIX}{project_id}")
    if not task or task.status != TaskStatus.COMPLETED:
        return {"reading": _job(task) if task else None, "pilot": None}
    task, pilot = await _candidate(db, org_id, project_id)
    calc = await _latest(db, org_id, ui_pilot.calculation_job_name(task.id, pilot["revision"]))
    quantity = calc.result["quantity"] if calc and calc.status == TaskStatus.COMPLETED else None
    return {"reading": _job(task), "pilot": pilot, "calculation": _job(calc) if calc else None,
            "quantity": quantity, "can_submit": ui_pilot.can_submit(pilot, quantity)}


@router.post("/start", status_code=202, dependencies=[Depends(require_project_editable)])
async def start(project_id: UUID, body: StartRequest, db: AsyncSession = Depends(get_db),
                org_id: UUID = Depends(get_current_org_id), _role=Depends(require_member_role)):
    await _project(db, project_id, org_id, write=True)
    name = f"{ui_pilot.READ_TASK_PREFIX}{project_id}"
    existing = await _latest(db, org_id, name)
    if existing and existing.status != TaskStatus.FAILED:
        return _job(existing)
    floor = await db.scalar(select(Floor.id).where(Floor.id == body.floor_id, Floor.project_id == project_id))
    drawing = await db.scalar(select(Drawing).where(Drawing.id == body.drawing_id, Drawing.project_id == project_id))
    if not floor or not drawing:
        raise HTTPException(404, "この案件に保管した図面と階を選んでください")
    if drawing.mime != "application/pdf" or drawing.page_count != 1 or drawing.size_bytes > ui_pilot.MAX_PDF_BYTES:
        raise HTTPException(422, "開発用の1頁PDFを選んでください")
    return await _dispatch(db, org_id, name, project_id, drawing_id=str(drawing.id), floor_id=str(floor))


@router.post("/answer", dependencies=[Depends(require_project_editable)])
async def save_answer(project_id: UUID, body: ui_pilot.Answer, db: AsyncSession = Depends(get_db),
                      org_id: UUID = Depends(get_current_org_id), user: User = Depends(require_member_role)):
    await _project(db, project_id, org_id, write=True)
    task, pilot = await _candidate(db, org_id, project_id)
    if body.revision != pilot["revision"]:
        raise HTTPException(409, "確認内容が更新されました。開き直して確かめてください")
    try:
        updated = ui_pilot.answer(pilot, body, str(user.id))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    task.result = {**task.result, "pilot": updated}
    await db.commit()
    return {"revision": updated["revision"]}


@router.post("/calculate", status_code=202, dependencies=[Depends(require_project_editable)])
async def recalculate(project_id: UUID, body: CalculateRequest, db: AsyncSession = Depends(get_db),
                      org_id: UUID = Depends(get_current_org_id), _role=Depends(require_member_role)):
    await _project(db, project_id, org_id, write=True)
    task, pilot = await _candidate(db, org_id, project_id)
    if body.revision != pilot["revision"]:
        raise HTTPException(409, "確認内容が更新されました。開き直して確かめてください")
    name = ui_pilot.calculation_job_name(task.id, body.revision)
    existing = await _latest(db, org_id, name)
    if existing and existing.status in ACTIVE:
        return _job(existing)
    return await _dispatch(db, org_id, name, project_id, read_id=str(task.id), result={"revision": body.revision})


@router.get("/report/{edition}/{format}")
async def export(project_id: UUID, edition: Literal["draft", "submission"], format: Literal["xlsx", "pdf"],
                 revision: int, db: AsyncSession = Depends(get_db), org_id: UUID = Depends(get_current_org_id),
                 _user: User = Depends(require_export_permission)):
    await _project(db, project_id, org_id)
    task, pilot = await _candidate(db, org_id, project_id)
    if revision != pilot["revision"]:
        raise HTTPException(409, "確認内容が更新されました。開き直して確かめてください")
    calc = await _latest(db, org_id, ui_pilot.calculation_job_name(task.id, revision))
    quantity = calc.result["quantity"] if calc and calc.status == TaskStatus.COMPLETED else None
    if not quantity or (edition == "submission" and not ui_pilot.can_submit(pilot, quantity)):
        raise HTTPException(409, "現在の確認内容で計算し、保留がないことを確かめてください")
    models = ui_pilot.reports(pilot, quantity)
    model = models["社内向け" if edition == "draft" else "提出用"]
    cover = model["表紙"]
    if edition == "draft":
        cover["頁上の印"] = "／".join(filter(None, ("開発用の仮帳票", cover["頁上の印"])))
    else:
        cover["開発時の注記"] = "開発用（合成図面）"
    excel, pdf = render_report(model)
    return Response(
        excel if format == "xlsx" else pdf,
        media_type=("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                    if format == "xlsx" else "application/pdf"),
        headers={"Content-Disposition": f'attachment; filename="reading-v2-{edition}.{format}"',
                 "Cache-Control": "no-store"},
    )
