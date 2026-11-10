"""Local trial preparation, explicit approval, cancellation and queued execution."""
from datetime import timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_db, get_current_user, get_current_org_id, require_member_role, require_floor_editable
from src.api.members import verify_floor_access
from src.config import settings
from src.db.models import LocalTrialPreparation, LocalTrialCancellation, User
from src.services.local_trial_preview import LocalTrialPreviewRequest
from src.services.local_trial_render import LocalTrialRenderError
from src.services.local_trial_storage import read_trial_image, verify_trial_files
from src.services.local_trial_policy import canonical_sha256
from src.services.local_trial_workflow import (
    ACTIVE, TrialWorkflowError, create_preparation, approve_preparation, public_trial, require_fresh,
    resolve_trial_key, cancel_preparation,
)

router = APIRouter()


class PrepareRequest(LocalTrialPreviewRequest):
    preview_digest: str = Field(pattern=r"^[a-f0-9]{64}$")


class VersionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    generation: StrictInt = Field(ge=1)


class ExecuteRequest(VersionRequest):
    contract_digest: str = Field(pattern=r"^[a-f0-9]{64}$")


class ApprovalRequest(ExecuteRequest):
    api_subtotal_limit_usd: str = Field(min_length=1, max_length=64)
    consent: StrictBool


def problem(exc):
    if str(exc) == "trial_storage_quota":
        return HTTPException(507, "試験画像の保存容量上限です。保存済みの試験記録を確認してください。原本や記録を自動削除していません。")
    if isinstance(exc, LocalTrialRenderError):
        return HTTPException(422, {"code": exc.code, "message": exc.details.get("reason",
            "指定範囲を画像化できません。対応形式と範囲を確認してください。"), **exc.details})
    return HTTPException(409, "原図・入力・期限・承認・実行条件が変わりました。対象を検査し直してください。")


async def owned_row(db, floor_id, trial_id, actor, org_id, lock=True):
    await verify_floor_access(db, floor_id, org_id)
    query = select(LocalTrialPreparation).where(LocalTrialPreparation.id == trial_id,
        LocalTrialPreparation.floor_id == floor_id, LocalTrialPreparation.organization_id == org_id,
        LocalTrialPreparation.actor_id == actor.id)
    if lock:
        query = query.with_for_update()
    row = await db.scalar(query.execution_options(populate_existing=True))
    if row is None:
        raise HTTPException(404, "試験の準備が見つかりません")
    return row


@router.post("/floors/{floor_id}/local-trial-preparations", dependencies=[Depends(require_floor_editable)])
async def prepare_trial(floor_id: UUID, body: PrepareRequest, response: Response,
    db: AsyncSession = Depends(get_db), actor: User = Depends(require_member_role), org_id: UUID = Depends(get_current_org_id)):
    response.headers["Cache-Control"] = "private, no-store"
    floor = await verify_floor_access(db, floor_id, org_id)
    request = LocalTrialPreviewRequest.model_validate(body.model_dump(exclude={"preview_digest"}))
    try:
        row = await create_preparation(db, request, body.preview_digest, floor=floor, actor=actor)
        await db.commit()
        return public_trial(row)
    except ValueError as exc:
        await db.rollback()
        raise problem(exc) from exc


@router.get("/floors/{floor_id}/local-trial-preparations/{trial_id}")
async def get_trial(floor_id: UUID, trial_id: UUID, response: Response,
    db: AsyncSession = Depends(get_db), actor: User = Depends(get_current_user), org_id: UUID = Depends(get_current_org_id)):
    response.headers["Cache-Control"] = "private, no-store"
    row = await owned_row(db, floor_id, trial_id, actor, org_id, lock=False)
    cancellation = await db.get(LocalTrialCancellation, row.id)
    if cancellation:
        return public_trial(row, cancellation)
    if row.status in ACTIVE:
        try:
            await require_fresh(db, row)
            now = await db.scalar(select(func.clock_timestamp()))
            if row.status == "running" and ((row.worker_started_at is None and row.queued_at is not None and row.queued_at + timedelta(minutes=5) < now)
                or (row.worker_started_at is not None and row.worker_started_at + timedelta(hours=1) < now)):
                row.status = "unknown"
                row.generation += 1
        except ValueError:
            row.status = "invalidated"
            row.generation += 1
        await db.commit()
    return public_trial(row)


@router.get("/floors/{floor_id}/local-trial-preparations/{trial_id}/images/{index}")
async def get_trial_image(floor_id: UUID, trial_id: UUID, index: int,
    db: AsyncSession = Depends(get_db), actor: User = Depends(get_current_user), org_id: UUID = Depends(get_current_org_id)):
    row = await owned_row(db, floor_id, trial_id, actor, org_id, lock=False)
    if row.status in {"invalidated", "revoked"} or await db.get(LocalTrialCancellation, row.id):
        raise HTTPException(409, "この試験対象は失効しています")
    try:
        import asyncio
        if row.status == "review_ready":
            # Expired execution consent does not destroy the recorded evidence.
            if canonical_sha256(row.manifest) != row.contract_digest:
                raise TrialWorkflowError("contract_changed")
            await asyncio.to_thread(verify_trial_files, row)
        else:
            await require_fresh(db, row)
        image = await asyncio.to_thread(read_trial_image, row, index)
    except ValueError as exc:
        raise problem(exc) from exc
    return Response(image, media_type="image/png", headers={"Cache-Control": "private, no-store"})


@router.post("/floors/{floor_id}/local-trial-preparations/{trial_id}/approval", dependencies=[Depends(require_floor_editable)])
async def approve_trial(floor_id: UUID, trial_id: UUID, body: ApprovalRequest,
    db: AsyncSession = Depends(get_db), actor: User = Depends(require_member_role), org_id: UUID = Depends(get_current_org_id)):
    row = await owned_row(db, floor_id, trial_id, actor, org_id)
    try:
        await approve_preparation(db, row, generation=body.generation, digest=body.contract_digest,
                                  limit=body.api_subtotal_limit_usd, consent=body.consent)
        # Fail before consent is saved if the organization has no permitted key.
        await resolve_trial_key(db, org_id)
        await db.commit()
        return public_trial(row)
    except ValueError as exc:
        await db.rollback()
        raise problem(exc) from exc


@router.post("/floors/{floor_id}/local-trial-preparations/{trial_id}/revoke")
async def revoke_trial(floor_id: UUID, trial_id: UUID, body: VersionRequest,
    db: AsyncSession = Depends(get_db), actor: User = Depends(require_member_role), org_id: UUID = Depends(get_current_org_id)):
    # Cancellation remains available after project approval or policy expiry.
    row = await owned_row(db, floor_id, trial_id, actor, org_id, lock=False)
    cancellation = await db.get(LocalTrialCancellation, row.id)
    if cancellation:
        return public_trial(row, cancellation)
    if row.generation != body.generation:
        if row.status in {"revoked", "invalidated"}:
            return public_trial(row)
        raise HTTPException(409, "試験の世代が変わりました")
    await cancel_preparation(db, row)
    await db.commit()
    return public_trial(row, await db.get(LocalTrialCancellation, row.id))


@router.post("/floors/{floor_id}/local-trial-preparations/{trial_id}/execute", status_code=202,
             dependencies=[Depends(require_floor_editable)])
async def execute_trial(floor_id: UUID, trial_id: UUID, body: ExecuteRequest,
    db: AsyncSession = Depends(get_db), actor: User = Depends(require_member_role), org_id: UUID = Depends(get_current_org_id)):
    row = await owned_row(db, floor_id, trial_id, actor, org_id)
    try:
        if (not settings.LOCAL_TRIAL_LIVE_ENABLED or row.status != "approved" or not row.approval
            or row.generation != body.generation or row.contract_digest != body.contract_digest):
            raise TrialWorkflowError("explicit_current_approval_required")
        await require_fresh(db, row)
        await resolve_trial_key(db, org_id)
        row.status = "running"
        row.queued_at = await db.scalar(select(func.clock_timestamp()))
        await db.commit()
    except ValueError as exc:
        await db.rollback()
        raise problem(exc) from exc
    try:
        from src.tasks.local_trial_tasks import execute_local_trial
        execute_local_trial.apply_async(args=[str(row.id)], retry=False)
    except Exception:
        # Broker outcome can be unknown. Leave the row claimed for queueing; a
        # repeated execute cannot publish a second task. Status/revoke still work.
        raise HTTPException(503, "起動結果を確認できません。再実行せず状態を再確認してください。") from None
    return public_trial(row)
