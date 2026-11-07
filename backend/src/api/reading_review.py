"""読取確認の画面へ渡す検査結果（2026-11-07）。読むだけで、数量も部材も変えない。"""
import asyncio
import unicodedata
from collections import Counter, OrderedDict
from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_org_id, get_current_user, get_db
from src.api.members import verify_floor_access
from src.db.models import Drawing, Floor, Member, User
from src.services.drawing_service import DrawingService
from src.services.import_pipeline_service import ImportPipelineService
from src.services.reading_checks import overlay_from_grid_labels, overlay_from_members, run_checks

router = APIRouter()

_WORD_CACHE_SIZE = 8
_word_cache: "OrderedDict[tuple[str, int], list[dict]]" = OrderedDict()
_word_lock = asyncio.Lock()


async def _page_words(db: AsyncSession, drawing: Drawing, page: int) -> list[dict]:
    key = (str(drawing.id), page)
    async with _word_lock:
        cached = _word_cache.get(key)
        if cached is not None:
            _word_cache.move_to_end(key)
            return cached
    try:
        content, _ = await DrawingService.validated_content(db, drawing)
    except (ValueError, FileNotFoundError):
        return []
    words = await run_in_threadpool(ImportPipelineService._extract_pdf_text_evidence, content, page)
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
            drawing_info = {"id": str(drawing.id), "page": page,
                            "image_url": f"/api/projects/{floor.project_id}/drawings/{drawing.id}/pages/{page}/image"}
            words = await _page_words(db, drawing, page)

    overlay = overlay_from_grid_labels(words, page_members) or overlay_from_members(page_members)
    other_names = (await db.execute(select(Member.name).join(Floor, Member.floor_id == Floor.id).where(
        Floor.project_id == floor.project_id, Member.floor_id != floor_id,
        Member.is_deleted.is_not(True)))).scalars().all()
    checks = run_checks(members, words, overlay, frozenset(unicodedata.normalize("NFKC", name).strip()
                                                            for name in other_names if name),
                        {str(member["id"]) for member in page_members})
    return {"drawing": drawing_info, "overlay": overlay, "quantity_basis": floor.project.quantity_basis,
            "flags": checks["flags"], "missing_symbols": checks["missing_symbols"],
            "page_member_ids": [str(member["id"]) for member in page_members]}
