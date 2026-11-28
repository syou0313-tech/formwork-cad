"""確かめ（読みの確かめ・図面の質疑）の API（板 T-Q0 の (4)・2026-11-29）

    GET  /api/projects/{project_id}/confirmations
        確かめを質問の一覧の段ごとに（聞き直す → 未回答 → 答えた）。読むだけ。?include_withdrawn=true で取り下げも
    GET  /api/projects/{project_id}/confirmations/drawing-queries
        図面の質疑の一覧（根拠つき・帳票の元）。外へは送らない
    POST /api/projects/{project_id}/confirmations/sync
        今の見張りの疑いから確かめを作り直す（同じ指紋は重ねない・材料が変わった答えは聞き直す・消えた疑いは取り下げ）
    PUT  /api/projects/{project_id}/confirmations/{confirmation_id}/answer
        確かめに答える（画面が見ていた材料の指紋を付ける。違えば 409）。null は答えを外す。操作の記録に残す

この段では計算は今の置き場（案件の設定 watch_answers など）を読む。確かめの答えで数量を変えるのは (5) で読む側を
切り替えてから。だから答えても要再計算の印は付けない。
"""
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_org_id, get_current_user, get_db, require_project_editable
from src.core.permissions import Role, has_permission
from src.db.models import Project, User
from src.services import confirmations as service
from src.services.operation_log_service import build_entry, log_operations
from src.services.watches.service import run_watches

router = APIRouter()

CODE_CHANGED = "CONFIRMATION_CHANGED"


class AnswerBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # 選択肢の値か、値の項目の値（数・文字・真偽）。null は答えを外す
    value: str | float | bool | None = None
    reason: str = Field(default="", max_length=500)
    # 画面が見ていた確かめの材料の指紋（無い確かめは null）。今の指紋と違えば断る
    basis_digest: str | None = Field(default=None, max_length=64)


async def _project(db: AsyncSession, project_id: UUID, org_id: UUID) -> Project:
    """他組織の案件は 404（存在を漏らさない。ほかの API と同じ扱い）"""
    project = (await db.execute(
        select(Project).where(Project.id == project_id).where(Project.organization_id == org_id)
    )).scalar_one_or_none()
    if project is None:
        raise HTTPException(status_code=404, detail="プロジェクトが見つかりません")
    return project


def _member_role(user: User) -> None:
    if not has_permission(user.role, Role.MEMBER):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="確かめに答える権限がありません")


@router.get("/projects/{project_id}/confirmations")
async def get_confirmations(
    project_id: UUID,
    include_withdrawn: bool = False,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    await _project(db, project_id, org_id)
    return await service.listing(db, project_id, include_withdrawn=include_withdrawn)


@router.get("/projects/{project_id}/confirmations/drawing-queries")
async def get_drawing_queries(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    await _project(db, project_id, org_id)
    return {"items": await service.drawing_queries(db, project_id)}


@router.post("/projects/{project_id}/confirmations/sync")
async def post_sync(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_project_editable),
):
    _member_role(current_user)
    project = await _project(db, project_id, org_id)
    result = await service.sync_from_watch(db, project_id, await run_watches(db, project))
    await db.commit()
    return {"sync": result, **(await service.listing(db, project_id))}


@router.put("/projects/{project_id}/confirmations/{confirmation_id}/answer")
async def put_answer(
    project_id: UUID,
    confirmation_id: UUID,
    body: AnswerBody,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_project_editable),
):
    _member_role(current_user)
    project = await _project(db, project_id, org_id)
    try:
        row, before = await service.answer_confirmation(
            db, project_id, confirmation_id, value=body.value, reason=body.reason,
            basis_digest=body.basis_digest, user_id=current_user.id)
    except LookupError:
        raise HTTPException(status_code=404, detail="確かめが見つかりません")
    except service.ConfirmationChanged as exc:
        await db.rollback()
        return JSONResponse(status_code=409, content={"error": {"code": CODE_CHANGED, "message": str(exc)}})
    except service.ConfirmationRefused as exc:
        await db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))
    if before != row.answer:
        # 答えと記録を同じ取引で確定する（記録に失敗したら答えごと巻き戻る）
        await log_operations(db, [build_entry(
            user_id=current_user.id, project_id=project_id, action_type="SETTINGS_UPDATE",
            target_table="confirmations", target_id=row.id, target_name=project.name,
            old_value={"confirmation": {"target_key": row.target_key, "answer": before}},
            new_value={"confirmation": {"target_key": row.target_key, "answer": row.answer}},
        )])
    else:
        await db.commit()
    return service.row_json(row)
