"""読取確認の画面へ渡す検査結果（2026-11-07）。読むだけで、数量も部材も変えない。"""
import asyncio
import hashlib
import unicodedata
from collections import Counter, OrderedDict
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_org_id, get_current_user, get_db
from src.api.members import verify_floor_access
from src.core.permissions import Role, has_permission
from src.db.models import Drawing, Floor, Member, MemberSchedule, User
from src.services.drawing_service import DrawingService
from src.services.import_pipeline_service import ImportPipelineService
from src.services.local_trial_preview import (
    LocalTrialPreviewRequest, LocalTrialPreviewUnavailable, inspect_local_trial_preview,
)
from src.services.reading_checks import overlay_from_grid_labels, overlay_from_members, run_checks

router = APIRouter()

_WORD_CACHE_SIZE = 8
_word_cache: "OrderedDict[tuple[str, int, str], list[dict]]" = OrderedDict()
_word_lock = asyncio.Lock()


async def _page_source(db: AsyncSession, drawing: Drawing, page: int) -> tuple[bytes, str] | None:
    # Revalidate physical bytes before every cache lookup, including missing/corrupt sources.
    # This existing helper can refresh Drawing metadata; this is not a read-only inspector.
    try:
        content, page_count = await DrawingService.validated_content(db, drawing)
    except (ValueError, FileNotFoundError):
        return None
    if page < 1 or page > page_count:
        return None
    digest = await run_in_threadpool(lambda: hashlib.sha256(content).hexdigest())
    return content, digest


async def _page_words(
    db: AsyncSession, drawing: Drawing, page: int,
    *, source: tuple[bytes, str] | None = None,
) -> list[dict]:
    source = source if source is not None else await _page_source(db, drawing, page)
    if source is None:
        return []
    content, digest = source
    key = (str(drawing.id), page, digest)
    async with _word_lock:
        cached = _word_cache.get(key)
        if cached is not None:
            _word_cache.move_to_end(key)
            return cached
    words = await run_in_threadpool(ImportPipelineService._extract_pdf_text_evidence, content, page, True)
    async with _word_lock:
        _word_cache[key] = words
        while len(_word_cache) > _WORD_CACHE_SIZE:
            _word_cache.popitem(last=False)
    return words


def _as_dict(member: Member) -> dict:
    return {
        "id": member.id, "type": getattr(member.type, "value", member.type), "name": member.name,
        "width": member.width, "depth": member.depth, "height": member.height,
        "pos_x": member.pos_x, "pos_y": member.pos_y, "pos_z": member.pos_z,
        "relative_x": member.relative_x, "relative_y": member.relative_y,
        "source_bbox": member.source_bbox, "ai_extracted": member.ai_extracted,
        "properties": member.properties, "bottom_face_policy": member.bottom_face_policy,
    }


@router.get("/floors/{floor_id}/reading-review")
async def reading_review(
    floor_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    floor = await verify_floor_access(db, floor_id, org_id)
    rows = (await db.execute(select(Member).where(
        Member.floor_id == floor_id, Member.is_deleted.is_not(True)))).scalars().all()
    members = [_as_dict(row) for row in rows]

    sources = Counter((row.source_drawing_id, row.source_page or 1) for row in rows if row.source_drawing_id)
    drawing_info, words, page_members = None, [], members
    if sources:
        (drawing_id, page), _ = sources.most_common(1)[0]
        # 同じ階に別の図面から取り込んだ部材があっても、この図面の文字や座標と比べない
        page_ids = {str(row.id) for row in rows
                    if row.source_drawing_id == drawing_id and (row.source_page or 1) == page}
        page_members = [member for member in members if str(member["id"]) in page_ids]
        drawing = (await db.execute(select(Drawing).where(
            Drawing.id == drawing_id, Drawing.project_id == floor.project_id))).scalar_one_or_none()
        if drawing is not None:
            source = await _page_source(db, drawing, page)
            if source is not None:
                # The query changes the old unversioned browser-cache key. The image GET
                # checks this digest against its captured bytes and rejects a later replacement.
                drawing_info = {"id": str(drawing.id), "page": page,
                                "image_url": f"/api/projects/{floor.project_id}/drawings/{drawing.id}/pages/{page}/image?source_sha256={source[1]}"}
                words = await _page_words(db, drawing, page, source=source)

    overlay = overlay_from_grid_labels(words, page_members) or overlay_from_members(page_members)
    other_names = (await db.execute(select(Member.name).join(Floor, Member.floor_id == Floor.id).where(
        Floor.project_id == floor.project_id, Member.floor_id != floor_id,
        Member.is_deleted.is_not(True)))).scalars().all()
    # 断面を引き当てた断面リストの行の備考（端部と中央で断面が違う梁を知らせるため）
    schedule_ids: dict[str, list[str]] = {}
    for member in members:
        evidence = (member.get("ai_extracted") or {}).get("schedule_evidence")
        if isinstance(evidence, dict) and evidence.get("id"):
            schedule_ids.setdefault(str(evidence["id"]), []).append(str(member["id"]))
    schedule_remarks: dict[str, str] = {}
    if schedule_ids:
        wanted = []
        for raw in schedule_ids:
            try:
                wanted.append(UUID(raw))
            except ValueError:
                continue
        for schedule_id, remarks in (await db.execute(select(MemberSchedule.id, MemberSchedule.remarks).where(
                MemberSchedule.project_id == floor.project_id, MemberSchedule.id.in_(wanted)))).all():
            for member_id in schedule_ids.get(str(schedule_id), []):
                if remarks:
                    schedule_remarks[member_id] = remarks
    checks = run_checks(members, words, overlay, frozenset(unicodedata.normalize("NFKC", name).strip()
                                                            for name in other_names if name),
                        {str(member["id"]) for member in page_members}, schedule_remarks)
    return {"drawing": drawing_info, "overlay": overlay, "quantity_basis": floor.project.quantity_basis,
            "flags": checks["flags"], "missing_symbols": checks["missing_symbols"],
            "page_member_ids": [str(member["id"]) for member in page_members]}


@router.post("/floors/{floor_id}/local-trial-preview")
async def local_trial_preview(
    floor_id: UUID,
    payload: LocalTrialPreviewRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """Inspect a selection only. No writes, AI calls, approval or budget reservation."""
    response.headers["Cache-Control"] = "private, no-store"
    role = current_user.role
    if not isinstance(role, str) or not has_permission(role, Role.VIEWER):
        raise HTTPException(403, "閲覧権限を確認できません", headers={"Cache-Control": "private, no-store"})
    with db.no_autoflush:
        floor = await verify_floor_access(db, floor_id, org_id)
        drawing = (await db.execute(select(Drawing).where(
            Drawing.id == payload.drawing_id,
            Drawing.project_id == floor.project_id,
        ))).scalar_one_or_none()
    if drawing is None:
        raise HTTPException(404, "図面が見つかりません", headers={"Cache-Control": "private, no-store"})
    try:
        return await inspect_local_trial_preview(
            payload, drawing=drawing, project_id=floor.project_id, floor_id=floor_id,
            organization_id=org_id, actor_id=current_user.id,
        )
    except LocalTrialPreviewUnavailable as exc:
        raise HTTPException(
            409, "原図の版・頁・保存状態を確認できません。図面を読み直してください。",
            headers={"Cache-Control": "private, no-store"},
        ) from exc
