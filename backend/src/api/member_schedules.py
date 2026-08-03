"""部材符号表 API（AI 2段階読み取りの第1段・2026-07-28 フェーズ1-2）

- POST /projects/{id}/import/schedule : 断面リスト頁をAI読み取りして符号表に保存
- GET  /projects/{id}/schedules       : 符号表の一覧
- PUT  /projects/{id}/schedules/{sid} : 人間による上書き（is_manual=True で再読取から保護）
- DELETE 行/全行
"""
import logging
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import (
    get_current_org_id,
    get_current_user,
    get_db,
    require_project_editable,
)
from src.core.permissions import Role, has_permission
from src.db.models import MemberSchedule, Project, User
from src.services.drawing_preprocess_service import DrawingPreprocessService
from src.services.member_schedule_service import (
    MemberScheduleService, normalize_floor_scope, normalize_symbol,
)

logger = logging.getLogger(__name__)

router = APIRouter()


class ScheduleUpdate(BaseModel):
    member_type: str | None = Field(default=None, pattern="^(COL|GIR|BEM|WAL|SLB|FGB|FND|OTH)$")
    width_mm: float | None = Field(default=None, ge=0, le=10000)
    depth_mm: float | None = Field(default=None, ge=0, le=10000)
    remarks: str | None = Field(default=None, max_length=255)
    # 階別断面（段階2-3）。"2F" 等の階名。階を特定しない行は "共通"
    floor_scope: str | None = Field(default=None, max_length=16)


async def _verify_project(db: AsyncSession, project_id: UUID, org_id: UUID) -> Project:
    result = await db.execute(
        select(Project).where(Project.id == project_id)
        .where(Project.organization_id == org_id)
    )
    project = result.scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=404, detail="プロジェクトが見つかりません")
    return project


def _require_member(current_user: User) -> None:
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="符号表を編集する権限がありません")


def _row(r: MemberSchedule) -> dict:
    return {
        "id": r.id, "symbol": r.symbol, "floor_scope": r.floor_scope,
        "member_type": r.member_type,
        "width": r.width, "depth": r.depth, "remarks": r.remarks,
        "source_page": r.source_page, "confidence": r.confidence,
        "is_manual": r.is_manual,
    }


@router.post("/projects/{project_id}/import/schedule")
async def import_schedule(
    project_id: UUID,
    file: UploadFile | None = File(None),
    drawing_id: UUID | None = Query(None, description="保管済み図面のID（file の代わりに参照）"),
    page: int = Query(1, ge=1, description="PDF の場合に読み取るページ番号（1始まり）"),
    floor_scope: str | None = Query(
        None, max_length=16,
        description="この断面リストが適用される階（'2F' 等）。未指定は '共通'（全階のフォールバック）"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_project_editable),
):
    """断面リスト（柱・梁リスト）頁をAI読み取りし、符号→寸法の対応表を保存する"""
    _require_member(current_user)
    await _verify_project(db, project_id, org_id)

    if drawing_id is not None:
        from src.services.drawing_service import DrawingService
        drawing = await DrawingService.get_for_project(db, drawing_id, project_id)
        if drawing is None:
            raise HTTPException(status_code=404, detail="指定の図面が見つかりません")
        try:
            content = DrawingService.read_bytes(drawing)
        except FileNotFoundError as e:
            raise HTTPException(status_code=410, detail=str(e))
    elif file is not None:
        content = await file.read()
    else:
        raise HTTPException(status_code=400, detail="file か drawing_id のどちらかを指定してください")
    mime = DrawingPreprocessService.detect_mime(content)
    if mime is None:
        raise HTTPException(status_code=400,
                            detail="対応していないファイル形式です（PDF/PNG/JPEG のみ）")
    try:
        image_bytes, image_mime, _meta = DrawingPreprocessService.prepare_image(content, page=page)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # APIキー解決は取込パイプラインと同一規約（project→org 登録キー→env フォールバック）
    from src.services.settings_service import SettingsService
    org_row = (await db.execute(
        text("SELECT organization_id FROM projects WHERE id = :pid"),
        {"pid": str(project_id)},
    )).first()
    api_key = await SettingsService.get_gemini_api_key(db, org_row[0]) if org_row else None

    from src.services.ai_vision_service import AIVisionService
    ai = AIVisionService(api_key=api_key)
    result = await ai.extract_member_schedule(image_bytes, mime_type=image_mime)
    if not result.get("success"):
        raise HTTPException(status_code=502,
                            detail=f"断面リストの読み取りに失敗しました: {result.get('error')}")

    schedules = result.get("schedules", [])
    stats = await MemberScheduleService.save_extracted(
        db, project_id, schedules, source_page=page, floor_scope=floor_scope)

    rows = (await db.execute(
        select(MemberSchedule).where(MemberSchedule.project_id == project_id)
        .order_by(MemberSchedule.floor_scope, MemberSchedule.symbol)
    )).scalars().all()
    return {
        "message": (f"符号表を読み取りました（{stats['saved']} 件保存・"
                    f"階 {normalize_floor_scope(floor_scope)}）"),
        "floor_scope": normalize_floor_scope(floor_scope),
        **stats,
        "total": len(rows),
        "schedules": [_row(r) for r in rows],
    }


@router.get("/projects/{project_id}/schedules")
async def list_schedules(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    await _verify_project(db, project_id, org_id)
    rows = (await db.execute(
        select(MemberSchedule).where(MemberSchedule.project_id == project_id)
        .order_by(MemberSchedule.floor_scope, MemberSchedule.symbol)
    )).scalars().all()
    return {"total": len(rows), "schedules": [_row(r) for r in rows]}


@router.put("/projects/{project_id}/schedules/{schedule_id}")
async def update_schedule(
    project_id: UUID,
    schedule_id: UUID,
    body: ScheduleUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_project_editable),
):
    """人間による上書き。is_manual=True になり、以後のAI再読取から保護される"""
    _require_member(current_user)
    await _verify_project(db, project_id, org_id)
    row = (await db.execute(
        select(MemberSchedule).where(MemberSchedule.id == schedule_id)
        .where(MemberSchedule.project_id == project_id)
    )).scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="符号が見つかりません")

    if body.member_type is not None:
        row.member_type = body.member_type
    if body.width_mm is not None:
        row.width = body.width_mm / 1000.0
    if body.depth_mm is not None:
        row.depth = body.depth_mm / 1000.0
    if body.remarks is not None:
        row.remarks = body.remarks
    if body.floor_scope is not None:
        row.floor_scope = normalize_floor_scope(body.floor_scope)
    row.is_manual = True
    row.confidence = 1.0
    try:
        await db.commit()
    except IntegrityError:
        # (階, 符号) が既存行と衝突。どちらを残すかは人が決めることなので、
        # 黙って上書きせず「同じ階に同じ符号が既にある」と返す
        await db.rollback()
        raise HTTPException(
            status_code=409,
            detail=f"階『{normalize_floor_scope(body.floor_scope)}』に符号が既に登録されています")
    return _row(row)


@router.delete("/projects/{project_id}/schedules/{schedule_id}")
async def delete_schedule(
    project_id: UUID,
    schedule_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_project_editable),
):
    _require_member(current_user)
    await _verify_project(db, project_id, org_id)
    result = await db.execute(
        delete(MemberSchedule).where(MemberSchedule.id == schedule_id)
        .where(MemberSchedule.project_id == project_id)
    )
    await db.commit()
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="符号が見つかりません")
    return {"message": "削除しました"}


@router.delete("/projects/{project_id}/schedules")
async def clear_schedules(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_project_editable),
):
    """符号表を全消去（読み直しのやり直し用）"""
    _require_member(current_user)
    await _verify_project(db, project_id, org_id)
    result = await db.execute(
        delete(MemberSchedule).where(MemberSchedule.project_id == project_id)
    )
    await db.commit()
    return {"message": f"{result.rowcount} 件を削除しました"}
