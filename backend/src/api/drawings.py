"""図面ファイル API（2026-07-28 フェーズ1-3）

- POST   /projects/{id}/drawings                     : 図面をアップロードして保管（1回だけ）
- GET    /projects/{id}/drawings                     : 保管済み図面の一覧
- GET    /projects/{id}/drawings/{did}/pages/{n}/thumbnail : ページサムネイル（PNG）
- DELETE /projects/{id}/drawings/{did}               : 図面の削除（実体・キャッシュ含む）
"""
import hashlib
import logging
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, Response, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from src.api.deps import (
    get_current_org_id,
    get_current_user,
    get_db,
    require_project_editable,
)
from src.core.permissions import Role, has_permission
from src.db.models import Drawing, Project, User
from src.services.drawing_service import MAX_DRAWING_BYTES, DrawingService

logger = logging.getLogger(__name__)

router = APIRouter()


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
                            detail="図面を操作する権限がありません")


def _etag_matches(if_none_match: str | None, etag: str) -> bool:
    """中継が弱い印（W/）を付けても、同じ画像なら同じと見る。"""
    return etag in [value.strip().removeprefix("W/") for value in (if_none_match or "").split(",")]


def _row(d: Drawing) -> dict:
    return {
        "id": d.id, "filename": d.filename, "mime": d.mime,
        "size_bytes": d.size_bytes, "page_count": d.page_count,
        "created_at": d.created_at,
    }


@router.post("/projects/{project_id}/drawings")
async def upload_drawing(
    project_id: UUID,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_project_editable),
):
    """図面をアップロードして保管する（以後の取込・寸法表読取は再送なしで参照）"""
    _require_member(current_user)
    await _verify_project(db, project_id, org_id)
    # 上限+1バイトで打ち切り、想定外の巨大入力を全量メモリ化しない。
    content = await file.read(MAX_DRAWING_BYTES + 1)
    try:
        row = await DrawingService.save_upload(db, project_id, file.filename or "", content)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    response = {"message": f"図面「{row.filename}」を保管しました（全{row.page_count}頁）", **_row(row)}
    # 図面の文字の手がかり（見張りの材料・AI を使わない）を読む処理を頼む。頼めなくても保管は成功のまま
    # （見落としの疑いの画面に「未読の図面」と出て、そこから読み直せる）
    try:
        from src.services.watches.drawing_words import start_reading

        await start_reading(db, project_id, org_id, [str(response["id"])])
    except Exception:  # noqa: BLE001
        logger.warning("図面の文字を読む処理を頼めませんでした: project=%s drawing=%s", project_id, response["id"])
    return response


@router.get("/projects/{project_id}/drawings/{drawing_id}/reading-plan")
async def drawing_reading_plan(
    project_id: UUID, drawing_id: UUID, material_kind: str | None = None, allow_ai: bool | None = None,
    db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """保管したPDFの資料種別と頁の行き先を手元の文字から確認する。外部送信・保存は行わない。"""
    from src.services.drawing_preprocess_service import DrawingPreprocessService
    from src.services.reading.material_plan import WORKFLOWS, prepare_registration

    await _verify_project(db, project_id, org_id)
    drawing = await DrawingService.get_for_project(db, drawing_id, project_id)
    if not drawing:
        raise HTTPException(status_code=404, detail="図面が見つかりません")
    if drawing.mime != "application/pdf":
        raise HTTPException(status_code=422, detail="PDFの図面を選んでください")
    if material_kind is not None and material_kind not in WORKFLOWS:
        raise HTTPException(status_code=422, detail="資料の種類を選び直してください")
    try:
        content = await run_in_threadpool(DrawingService.read_bytes, drawing)
        if not DrawingPreprocessService.is_pdf(content):
            raise ValueError("保管したファイルはPDFではありません")
        return await run_in_threadpool(prepare_registration, drawing.filename, content,
                                       material_kind=material_kind, allow_ai=allow_ai)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="保管済み図面のファイルが見つかりません")
    except ValueError:
        raise HTTPException(status_code=422, detail="図面の文字を読み取れませんでした")


@router.post("/projects/{project_id}/drawings/jww-preview")
async def jww_preview(
    project_id: UUID,
    response: Response,
    drawing_id: UUID | None = Form(None),
    file: UploadFile | None = File(None),
    selection: str | None = Form(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """外部送信、図面の保管、案件変更を伴わないJWWの範囲確認。"""
    from src.services.jww_preprocess_service import MAX_JWW_BYTES
    from src.services.jww_selection import SelectionConflict, parse_selection, preview

    await _verify_project(db, project_id, org_id)
    _require_member(current_user)
    if (drawing_id is None) == (file is None):
        raise HTTPException(400, "保管済み図面か手元のJWWを1つ選んでください。")
    try:
        request = parse_selection(selection)
        if drawing_id is not None:
            drawing = await DrawingService.get_for_project(db, drawing_id, project_id)
            if drawing is None:
                raise HTTPException(404, "図面が見つかりません。")
            if drawing.size_bytes > MAX_JWW_BYTES:
                raise HTTPException(413, "JWWは64MB以内にしてください。")
            content = await run_in_threadpool(DrawingService.read_bytes, drawing)
            if drawing.content_sha256 and drawing.content_sha256 != hashlib.sha256(content).hexdigest():
                raise SelectionConflict("保管時の原図と一致しません。原図を確認してください。")
        else:
            content = await file.read(MAX_JWW_BYTES + 1)
        if len(content) > MAX_JWW_BYTES:
            raise HTTPException(413, "JWWは64MB以内にしてください。")
        response.headers["Cache-Control"] = "private, no-store"
        return await run_in_threadpool(preview, content, request)
    except FileNotFoundError:
        raise HTTPException(410, "保管済みの原図が見つかりません。") from None
    except BlockingIOError as exc:
        raise HTTPException(429, str(exc), headers={"Retry-After": "3"}) from None
    except SelectionConflict as exc:
        raise HTTPException(409, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.get("/projects/{project_id}/drawings")
async def list_drawings(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    await _verify_project(db, project_id, org_id)
    rows = (await db.execute(
        select(Drawing).where(Drawing.project_id == project_id)
        .order_by(Drawing.created_at.desc())
    )).scalars().all()
    # page_roles: 頁の判定の結果。取込の画面が、AI を使わずに続きから開く（2026-11-24）
    return {"total": len(rows), "drawings": [{**_row(r), "page_roles": r.page_roles} for r in rows]}


@router.get("/projects/{project_id}/drawings/{drawing_id}/pages/{page}/thumbnail")
async def page_thumbnail(
    project_id: UUID,
    drawing_id: UUID,
    page: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """ページ選択用サムネイル（低解像度PNG・ディスクキャッシュ付き）"""
    await _verify_project(db, project_id, org_id)
    drawing = await DrawingService.get_for_project(db, drawing_id, project_id)
    if not drawing:
        raise HTTPException(status_code=404, detail="図面が見つかりません")
    try:
        content, page_count = await DrawingService.validated_content(db, drawing)
        data = await run_in_threadpool(
            DrawingService.thumbnail_png, drawing, page, content, page_count,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=410, detail=str(e))
    return Response(content=data, media_type="image/png",
                    headers={"Cache-Control": "private, no-store"})


@router.get("/projects/{project_id}/drawings/{drawing_id}/pages/{page}/image")
async def page_image(
    project_id: UUID,
    drawing_id: UUID,
    page: int,
    source_sha256: str | None = None,
    level: int = Query(default=1, ge=1, le=3),
    if_none_match: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """照合表示用のページ画像（PNG・寸法文字が読める解像度・ディスクキャッシュ付き）

    2026-07-30 フェーズ3-3: 内訳書の数量を図面上で目視検算するために使う。
    サムネイル(280px)は判読できないため別系統にしている。
    level は解像度の段（1 が全体の表示用・3 が一番細かい）。画面が表示の大きさに合わせて選ぶ。
    """
    await _verify_project(db, project_id, org_id)
    drawing = await DrawingService.get_for_project(db, drawing_id, project_id)
    if not drawing:
        raise HTTPException(status_code=404, detail="図面が見つかりません")
    try:
        content, page_count = await DrawingService.validated_content(db, drawing)
        if source_sha256 is not None:
            digest = await run_in_threadpool(lambda: hashlib.sha256(content).hexdigest())
            if source_sha256 != digest:
                raise HTTPException(status_code=409, detail="原図が変更されました。読取確認を再読み込みしてください")
        # 画面は毎回ここへ確かめに来る（権限・原図の変更・実体の有無は上で確かめ済み）。
        # 同じ画像を持っていれば、作り直しも送り直しもしない
        headers = {"Cache-Control": "private, no-cache",
                   "ETag": DrawingService.view_etag(drawing.content_sha256, page, level)}
        if 1 <= page <= page_count and _etag_matches(if_none_match, headers["ETag"]):
            return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=headers)
        data = await run_in_threadpool(
            DrawingService.page_png, drawing, page, content, page_count, level,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=410, detail=str(e))
    return Response(content=data, media_type="image/png", headers=headers)


@router.delete("/projects/{project_id}/drawings/{drawing_id}")
async def delete_drawing(
    project_id: UUID,
    drawing_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_project_editable),
):
    _require_member(current_user)
    project = (await db.execute(select(Project).where(Project.id == project_id,
        Project.organization_id == org_id).with_for_update()
        .execution_options(populate_existing=True))).scalar_one_or_none()
    if project is None:
        raise HTTPException(status_code=404, detail="プロジェクトが見つかりません")
    if (project.settings or {}).get("status") == "approved":
        raise HTTPException(status_code=423, detail="確定済み案件の図面は削除できません")
    drawing = await DrawingService.get_for_project(db, drawing_id, project_id)
    if not drawing:
        raise HTTPException(status_code=404, detail="図面が見つかりません")
    # Preserve provenance even when ON DELETE SET NULL removes the final link.
    # Existing human notes remain history, never silently become a valid review.
    old_review = (project.settings or {}).get("drawing_coverage_review")
    old_review = old_review if isinstance(old_review, dict) else {}
    project.settings = {**(project.settings or {}), "drawing_coverage_review": {
        **old_review, "version": old_review.get("version", 2), "checked": False,
        "invalidated_reason": "出典図面の削除により再照合が必要です",
        "invalidated_at": datetime.now(timezone.utc).isoformat(),
    }}
    await DrawingService.delete_record_and_files(db, drawing)
    return {"message": f"図面「{drawing.filename}」を削除しました"}
