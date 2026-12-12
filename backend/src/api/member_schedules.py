"""部材符号表 API（AI 2段階読み取りの第1段・2026-07-28 フェーズ1-2）

- POST /projects/{id}/import/schedule : 断面リスト頁をAI読み取りして符号表に保存
- GET  /projects/{id}/schedules       : 符号表の一覧
- PUT  /projects/{id}/schedules/{sid} : 人間による上書き（is_manual=True で再読取から保護）
- DELETE 行/全行
"""
import logging
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from src.api.deps import (
    get_current_org_id,
    get_current_user,
    get_db,
    require_project_editable,
)
from src.api.members import dimension_max_for
from src.core.permissions import Role, has_permission
from src.db.models import MemberSchedule, Project, User
from src.services.import_pipeline_service import _jww_read_adjusted_warning
from src.services.drawing_preprocess_service import DrawingPreprocessService
from src.services.drawing_service import MAX_DRAWING_BYTES
from src.services.jww_selection import SelectionConflict, parse_selection, region_warning
from src.services.member_geometry_refresh import schedule_geometry_refresh
from src.services.member_schedule_service import (
    MemberScheduleService,
    normalize_floor_scope,
    normalize_symbol,
)
from src.services.operation_log_service import log_operations
from src.services.schedule_review import apply_schedule, preview_schedule
from src.services.watches.drawing_words import request_rereading

logger = logging.getLogger(__name__)

router = APIRouter()


class ScheduleUpdate(BaseModel):
    expected_updated_at: datetime | None = None
    # STL＝鉄骨の部材（型枠の対象外。伏図の同じ符号を部材にしない）
    member_type: str | None = Field(default=None, pattern="^(COL|GIR|BEM|WAL|SLB|FGB|FND|OTH|STL)$")
    width_mm: float | None = Field(default=None, ge=0, le=10000)
    depth_mm: float | None = Field(default=None, ge=0, le=10000)
    remarks: str | None = Field(default=None, max_length=255)
    # 階別断面（段階2-3）。"2F" 等の階名。階を特定しない行は "共通"
    floor_scope: str | None = Field(default=None, max_length=16)


class ScheduleCreate(BaseModel):
    """符号表の手動追加（S8・2026-08-06）。単位は mm（更新APIと同じ流儀）"""
    symbol: str = Field(min_length=1, max_length=32)
    member_type: str = Field(pattern="^(COL|GIR|BEM|WAL|SLB|FGB|FND|OTH|STL)$")
    width_mm: float | None = Field(default=None, ge=0, le=10000)
    depth_mm: float | None = Field(default=None, ge=0, le=10000)
    height_mm: float | None = Field(default=None, ge=0, le=20000)
    remarks: str | None = Field(default=None, max_length=255)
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
        "updated_at": r.updated_at,
    }


@router.post("/projects/{project_id}/import/schedule")
async def import_schedule(
    project_id: UUID,
    file: UploadFile | None = File(None),
    drawing_id: UUID | None = Query(None, description="保管済み図面のID（file の代わりに参照）"),
    jww_selection: Annotated[str | None, Form()] = None,
    page: int = Query(
        1, ge=1,
        description="PDF・複数ページTIFFで読み取るページ番号（JWWは1固定）",
    ),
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

    validated_page_count = None
    if drawing_id is not None:
        from src.services.drawing_service import DrawingService
        drawing = await DrawingService.get_for_project(db, drawing_id, project_id)
        if drawing is None:
            raise HTTPException(status_code=404, detail="指定の図面が見つかりません")
        try:
            content, validated_page_count = await DrawingService.validated_content(db, drawing)
        except FileNotFoundError as e:
            raise HTTPException(status_code=410, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
    elif file is not None:
        content = await file.read(MAX_DRAWING_BYTES + 1)
    else:
        raise HTTPException(status_code=400, detail="file か drawing_id のどちらかを指定してください")
    if len(content) > MAX_DRAWING_BYTES:
        raise HTTPException(
            status_code=400,
            detail=(
                f"ファイルが大きすぎます（上限 "
                f"{MAX_DRAWING_BYTES // (1024 * 1024)}MB）"
            ),
        )
    mime = DrawingPreprocessService.detect_mime(content)
    if mime is None:
        raise HTTPException(
            status_code=400,
            detail=DrawingPreprocessService.unsupported_format_message(),
        )
    try:
        prepare_kwargs = {"page": page}
        selection = parse_selection(jww_selection)
        if selection:
            prepare_kwargs["jww_regions"] = selection.checked(content)
        if validated_page_count is not None:
            prepare_kwargs["validated_page_count"] = validated_page_count
        image_bytes, image_mime, prepared_meta = await run_in_threadpool(
            DrawingPreprocessService.prepare_image, content, **prepare_kwargs,
        )
    except SelectionConflict as exc:
        raise HTTPException(409, str(exc)) from None
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # APIキー解決は取込と共通。Anthropic は案件の所属組織に登録したキーのみ。
    from src.core.error_codes import DrawingAIKeyMissing
    from src.services.settings_service import SettingsService
    org_row = (await db.execute(
        text("SELECT organization_id FROM projects WHERE id = :pid"),
        {"pid": str(project_id)},
    )).first()
    try:
        api_key = await SettingsService.get_drawing_ai_api_key(db, org_row[0] if org_row else None)
    except DrawingAIKeyMissing as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    model_pro, model_flash = (await SettingsService.get_ai_models(db, org_row[0])
                              if org_row else (None, None))

    from src.services.ai_vision_service import AIVisionService
    from src.db.session import async_session_maker
    from src.services.ai_spend import AISpendGuard, bind_spend
    ai = AIVisionService(api_key=api_key, model_pro=model_pro, model_flash=model_flash)
    spend = AISpendGuard(async_session_maker, org_id, project_id=project_id, purpose="schedule")
    spend.start_page(page)
    bind_spend(ai, spend)
    # 断面リストの「階」を、この案件の階の名前から選ばせる（図面の「2階」「R階」を階の名前へ寄せる）
    floor_names = await MemberScheduleService.project_floor_names(db, project_id)
    # AI の応答待ち（最長 5 分）の間は取引を閉じ、接続をプールへ返す。読取しかしていない。
    # 保存は応答の後に新しい取引で行う
    await db.commit()
    result = await ai.extract_member_schedule(
        image_bytes, mime_type=image_mime, floor_names=floor_names or None)
    if not result.get("success"):
        raise HTTPException(status_code=502,
                            detail=f"断面リストの読み取りに失敗しました: {result.get('error')}")

    schedules = result.get("schedules", [])
    stats = await MemberScheduleService.save_extracted(
        db, project_id, schedules, source_page=page, floor_scope=floor_scope, org_id=org_id)
    await request_rereading(db, project_id, org_id)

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
        # JWW を補って読んだ時は人へ届ける（2026-12-12 点検）
        "warnings": [w for w in [_jww_read_adjusted_warning(prepared_meta), region_warning(prepared_meta)] if w],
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


class ScheduleSelection(BaseModel):
    selected: dict[UUID, str] = Field(min_length=1)


@router.get("/projects/{project_id}/schedules/review")
async def review_schedule(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    project = await _verify_project(db, project_id, org_id)
    writable = has_permission(current_user.role, Role.MEMBER) and (project.settings or {}).get("status") != "approved"
    return {"can_apply": writable, "items": await preview_schedule(db, project_id, dimension_max_for)}


@router.post("/projects/{project_id}/schedules/review")
async def apply_selected_schedule(
    project_id: UUID,
    body: ScheduleSelection,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_project_editable),
):
    _require_member(current_user)
    await MemberScheduleService.lock_project(db, project_id, org_id)
    changed, logs = await apply_schedule(db, project_id, current_user.id, body.selected, dimension_max_for)
    await log_operations(db, logs)
    if changed:
        schedule_geometry_refresh(background_tasks, project_id, changed)
    return {"applied": len(body.selected), "needs_recalculation": True}


# 一括追加の上限（実案件の符号は16件＝実務は数十件のオーダー）
BULK_SCHEDULE_LIMIT = 200


def _new_schedule_row(project_id: UUID, s: ScheduleCreate) -> MemberSchedule:
    return MemberSchedule(
        project_id=project_id,
        floor_scope=normalize_floor_scope(s.floor_scope),
        symbol=normalize_symbol(s.symbol),
        member_type=s.member_type,
        width=s.width_mm / 1000.0 if s.width_mm is not None else None,
        depth=s.depth_mm / 1000.0 if s.depth_mm is not None else None,
        height=s.height_mm / 1000.0 if s.height_mm is not None else None,
        remarks=s.remarks,
        source_page=None,
        confidence=1.0,
        is_manual=True,  # 人間が入れた行＝AI再読取から保護
    )


async def _reject_schedule_conflicts(
        db: AsyncSession, project_id: UUID,
        items: list[ScheduleCreate]) -> None:
    """(階, 正規化符号) の重複をリクエスト内・既存行の両方で拒否する（409）"""
    seen: dict[tuple[str, str], int] = {}
    errors: list[str] = []
    for i, s in enumerate(items, start=1):
        key = (normalize_floor_scope(s.floor_scope), normalize_symbol(s.symbol))
        if not key[1]:
            errors.append(f"{i}行目: 符号が空です")
            continue
        if key in seen:
            errors.append(
                f"{i}行目: 符号「{s.symbol}」（階 {key[0]}）が"
                f" {seen[key]}行目と重複しています")
            continue
        seen[key] = i
    existing = (await db.execute(
        select(MemberSchedule.floor_scope, MemberSchedule.symbol)
        .where(MemberSchedule.project_id == project_id)
    )).all()
    existing_keys = {(r[0], r[1]) for r in existing}
    for i, s in enumerate(items, start=1):
        key = (normalize_floor_scope(s.floor_scope), normalize_symbol(s.symbol))
        if key in existing_keys:
            errors.append(
                f"{i}行目: 階『{key[0]}』に符号「{s.symbol}」は既に登録されています")
    if errors:
        head = "。".join(errors[:5])
        raise HTTPException(
            status_code=409,
            detail=f"{len(errors)} 件の重複があるため1件も追加していません: {head}"
                   + ("ほか" if len(errors) > 5 else ""))


@router.post("/projects/{project_id}/schedules")
async def create_schedule(
    project_id: UUID,
    body: ScheduleCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_project_editable),
):
    """符号を1件手動追加する（S8）。AI読取を経由しない案件でも符号表を作れる"""
    _require_member(current_user)
    await MemberScheduleService.lock_project(db, project_id, org_id)
    await _reject_schedule_conflicts(db, project_id, [body])
    row = _new_schedule_row(project_id, body)
    db.add(row)
    try:
        await db.commit()
    except IntegrityError:
        # 事前チェックと commit の間の競合（同時登録）
        await db.rollback()
        raise HTTPException(
            status_code=409,
            detail=f"階『{normalize_floor_scope(body.floor_scope)}』に"
                   f"符号「{body.symbol}」は既に登録されています")
    await db.refresh(row)
    # 応答は合図の前に作る（合図が取引を巻き戻した時に、読んだ行の失効で落ちない）
    response = _row(row)
    await request_rereading(db, project_id, org_id)
    return response


@router.post("/projects/{project_id}/schedules/bulk")
async def bulk_create_schedules(
    project_id: UUID,
    body: list[ScheduleCreate],
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_project_editable),
):
    """符号の一括手動追加（S8: 表からの貼り付け投入。全件成功か全件拒否）"""
    _require_member(current_user)
    await MemberScheduleService.lock_project(db, project_id, org_id)
    if not body:
        raise HTTPException(status_code=400, detail="追加する符号がありません")
    if len(body) > BULK_SCHEDULE_LIMIT:
        raise HTTPException(
            status_code=400,
            detail=f"一度に追加できる符号は {BULK_SCHEDULE_LIMIT} 件までです"
                   f"（{len(body)} 件が指定されました）")
    await _reject_schedule_conflicts(db, project_id, body)
    rows = [_new_schedule_row(project_id, s) for s in body]
    db.add_all(rows)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=409,
            detail="符号の重複により追加できませんでした（同時に別の登録が行われた可能性）")
    response = {
        "message": f"符号を {len(rows)} 件追加しました",
        "created": len(rows),
        "schedules": [_row(r) for r in rows],
    }
    await request_rereading(db, project_id, org_id)
    return response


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
    await MemberScheduleService.lock_project(db, project_id, org_id)
    row = (await db.execute(
        select(MemberSchedule).where(MemberSchedule.id == schedule_id)
        .where(MemberSchedule.project_id == project_id)
        .execution_options(populate_existing=True)
    )).scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="符号が見つかりません")
    if body.expected_updated_at is not None and row.updated_at != body.expected_updated_at:
        raise HTTPException(409, "断面リストが変更されています。キャンセルして最新の行を確認してください。")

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
    await db.refresh(row)
    response = _row(row)
    await request_rereading(db, project_id, org_id)
    return response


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
    await MemberScheduleService.lock_project(db, project_id, org_id)
    result = await db.execute(
        delete(MemberSchedule).where(MemberSchedule.id == schedule_id)
        .where(MemberSchedule.project_id == project_id)
    )
    await db.commit()
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="符号が見つかりません")
    await request_rereading(db, project_id, org_id)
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
    await MemberScheduleService.lock_project(db, project_id, org_id)
    result = await db.execute(
        delete(MemberSchedule).where(MemberSchedule.project_id == project_id)
    )
    await db.commit()
    await request_rereading(db, project_id, org_id)
    return {"message": f"{result.rowcount} 件を削除しました"}
