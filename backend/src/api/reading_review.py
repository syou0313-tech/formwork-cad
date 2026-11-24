"""読取確認の画面へ渡す検査結果（2026-11-07）。検査の読み出しは、数量も部材も変えない。

2026-11-11（計画の追記 2 の確認 3-6）: 図面に符号があるのに部材になっていない符号に理由を付け、
人が「対象外にする」と決めた符号を案件の設定 dismissed_labels に残す（POST・DELETE）。面積は変えない。
"""
import asyncio
import hashlib
import unicodedata
from collections import Counter, OrderedDict
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from src.api.deps import APPROVED_STATUS, get_current_org_id, get_current_user, get_db, require_floor_editable
from src.api.members import verify_floor_access
from src.config import settings as app_settings
from src.core.permissions import Role, has_permission
from src.db.models import FLOOR_SCOPE_COMMON, Drawing, Floor, Member, MemberSchedule, Project, User
from src.services.drawing_service import DrawingService
from src.services.import_pipeline_service import ImportPipelineService
from src.services.local_trial_preview import (
    LocalTrialPreviewRequest, LocalTrialPreviewUnavailable, inspect_local_trial_preview,
)
from src.services.member_schedule_service import normalize_floor_scope
from src.services.operation_log_service import build_entry, log_operations
from src.services.reading_checks import overlay_from_grid_labels, overlay_from_members, run_checks
from src.services import unplaced_labels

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


async def _floor_page(db: AsyncSession, floor: Floor, floor_id: UUID) -> dict:
    """この階の部材と、部材の多くを読んだ図面の頁（文字・対応付け）。読取確認の読み出しと、対象外の印の検査で使う"""
    rows = (await db.execute(select(Member).where(
        Member.floor_id == floor_id, Member.is_deleted.is_not(True)))).scalars().all()
    members = [_as_dict(row) for row in rows]

    # この階の伏図は、この階の部材の出どころで一番多い頁。ほかの階の伏図から移ってきた部材（伏図の柱・壁を
    # 1 つ下の階へ移す扱い。部材に plan_floor_id が残っている）は数えない（本数しだいで頁が入れ替わると、
    # 対象外の印が当たらなくなる。2026-11-11 レビュー）
    def read_on_this_floor(row) -> bool:
        extracted = getattr(row, "ai_extracted", None)
        plan_floor = extracted.get("plan_floor_id") if isinstance(extracted, dict) else None
        return not plan_floor or str(plan_floor) == str(floor_id)

    sources = Counter((row.source_drawing_id, row.source_page or 1) for row in rows
                      if row.source_drawing_id and read_on_this_floor(row))
    drawing_info, words, page_members = None, [], members
    drawing_id, page = None, None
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
    return {"members": members, "page_members": page_members, "drawing_info": drawing_info, "words": words,
            "overlay": overlay, "drawing_id": str(drawing_id) if drawing_id else None, "page": page}


async def _other_floor_names(db: AsyncSession, floor: Floor, floor_id: UUID) -> frozenset[str]:
    """ほかの階の部材の符号（符号表の無い案件で、参考に描かれた他の階の部材を候補から外すのに使う）"""
    names = (await db.execute(select(Member.name).join(Floor, Member.floor_id == Floor.id).where(
        Floor.project_id == floor.project_id, Member.floor_id != floor_id,
        Member.is_deleted.is_not(True)))).scalars().all()
    return frozenset(unicodedata.normalize("NFKC", name).strip() for name in names if name)


async def _missing_labels(db: AsyncSession, floor: Floor, context: dict, fallback: list[dict]) -> list[dict]:
    """図面に符号があるのに部材になっていない符号（理由つき）。

    符号表（断面リスト）のある案件は、符号表を使って頁の文字から拾い直す（unplaced_labels.schedule_labels）。
    符号表の無い案件は、これまでの候補（fallback＝reading_checks の結果）に理由を付けるだけ。
    """
    schedule_rows = (await db.execute(select(
        MemberSchedule.symbol, MemberSchedule.member_type, MemberSchedule.floor_scope,
    ).where(MemberSchedule.project_id == floor.project_id))).all()
    if not schedule_rows:
        return unplaced_labels.with_reason(fallback)
    schedule_types = unplaced_labels.types_for_floor(
        schedule_rows, normalize_floor_scope(floor.name), FLOOR_SCOPE_COMMON)
    # この頁から読んで、ほかの階に置かれている部材（伏図の柱・壁を 1 つ下の階へ移した案件）。
    # その符号の文字を「部材が無い」と出さないために、突き合わせの相手に入れる
    moved: list[dict] = []
    if context["drawing_id"]:
        moved_rows = (await db.execute(select(Member).join(Floor, Member.floor_id == Floor.id).where(
            Floor.project_id == floor.project_id, Member.floor_id != floor.id,
            Member.source_drawing_id == UUID(context["drawing_id"]),
            Member.is_deleted.is_not(True)))).scalars().all()
        moved = [_as_dict(row) for row in moved_rows if (row.source_page or 1) == context["page"]]
    # 通り芯の記号は符号の形をしている。部材に残っている通り芯の名前（案件の全部の階）を候補から外す
    grid_names = (await db.execute(text("""
        SELECT DISTINCT name FROM (
            SELECT m.ai_extracted -> 'input_evidence' -> 'placement' ->> 'grid_x' AS name
            FROM members m JOIN floors f ON f.id = m.floor_id WHERE f.project_id = :pid
            UNION ALL
            SELECT m.ai_extracted -> 'input_evidence' -> 'placement' ->> 'grid_y'
            FROM members m JOIN floors f ON f.id = m.floor_id WHERE f.project_id = :pid
            UNION ALL
            SELECT g.label FROM grids g JOIN floors f ON f.id = g.floor_id WHERE f.project_id = :pid
        ) names WHERE name IS NOT NULL
    """), {"pid": floor.project_id})).scalars().all()
    return unplaced_labels.schedule_labels(
        context["members"], context["words"], context["overlay"], schedule_types, grid_names, moved)


@router.get("/floors/{floor_id}/reading-review")
async def reading_review(
    floor_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    floor = await verify_floor_access(db, floor_id, org_id)
    context = await _floor_page(db, floor, floor_id)
    members, words, overlay, page_members = (
        context["members"], context["words"], context["overlay"], context["page_members"])
    other_names = await _other_floor_names(db, floor, floor_id)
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
    checks = run_checks(members, words, overlay, other_names,
                        {str(member["id"]) for member in page_members}, schedule_remarks)
    candidates = await _missing_labels(db, floor, context, checks["missing_symbols"])
    open_items, dismissed = unplaced_labels.split_dismissed(
        candidates, unplaced_labels.saved_dismissed(floor.project.settings), str(floor_id),
        context["drawing_id"], context["page"])
    return {"drawing": context["drawing_info"], "overlay": overlay, "quantity_basis": floor.project.quantity_basis,
            "flags": checks["flags"], "missing_symbols": open_items,
            # 人が「対象外にする」と決めた符号（理由つき。戻せる）と、理由ごとの件数
            "dismissed_symbols": dismissed,
            # checked: 調べられたか（頁の文字があり、図面と部材の対応付けが作れて、部材がある時だけ）。
            # 偽の時の 0 件は「無い」ではなく「調べられなかった」
            "missing_summary": unplaced_labels.summary(
                open_items, dismissed, checked=bool(words) and overlay is not None and bool(members)),
            "dismiss_reasons": unplaced_labels.DEFAULT_DISMISS_REASON,
            "page_member_ids": [str(member["id"]) for member in page_members],
            # 「AI で試す範囲を選ぶ」を使える環境か。使えない環境では画面に出さない（開発中の文言を見せない・2026-11-24）
            "local_trial_available": app_settings.LOCAL_TRIAL_LIVE_ENABLED}


class DismissLabelBody(BaseModel):
    """部材になっていない符号を「対象外にする」（理由は必須）"""
    model_config = ConfigDict(extra="forbid")

    symbol: str
    reason: str
    all_same_symbol: bool = False
    page_x: float | None = None
    page_y: float | None = None


async def _project_for_update(db: AsyncSession, project_id: UUID) -> Project:
    """対象外の印は案件の設定の中の一覧。同時の書込で片方が消えないよう、行を取ってから読み直す。

    同じ接続が先に読んだ案件の写しを使わない（populate_existing）。図面の検証の記録が古い時は、候補を作る
    途中で取引が 1 回確定する（DrawingService.validated_content）。その後に別の画面が確定した設定（別の印・
    型枠の区分と決まり・承認）を、古い写しで書き戻さない。行を取った後で、承認済みになっていないかも見直す。
    """
    project = (await db.execute(select(Project).where(Project.id == project_id).with_for_update()
                                .execution_options(populate_existing=True))).scalar_one()
    if (project.settings or {}).get("status") == APPROVED_STATUS:
        raise HTTPException(status_code=409, detail="この案件は承認済みです。変更するには先に承認を取り消してください")
    return project


@router.post("/floors/{floor_id}/reading-review/dismissed")
async def dismiss_label(
    floor_id: UUID,
    body: DismissLabelBody,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_floor_editable),
):
    """部材になっていない符号を、理由を付けて「対象外」にする（面積は変えない・要再計算の印は付けない）。

    今の候補にある符号・位置だけを受ける。all_same_symbol なら、この階の同じ符号をまとめて対象外にする。
    """
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(status_code=403, detail="読取確認を変更する権限がありません")
    floor = await verify_floor_access(db, floor_id, org_id)
    context = await _floor_page(db, floor, floor_id)
    # 読み出し（GET）と同じ候補を相手にする
    fallback = run_checks(context["members"], context["words"], context["overlay"],
                          await _other_floor_names(db, floor, floor_id),
                          {str(member["id"]) for member in context["page_members"]})["missing_symbols"]
    candidates = await _missing_labels(db, floor, context, fallback)
    project = await _project_for_update(db, floor.project_id)
    saved = unplaced_labels.saved_dismissed(project.settings)
    open_items, _ = unplaced_labels.split_dismissed(
        candidates, saved, str(floor_id), context["drawing_id"], context["page"])
    try:
        entry = unplaced_labels.new_dismissal(
            floor_id=str(floor_id), drawing_id=context["drawing_id"], page=context["page"], symbol=body.symbol,
            all_same_symbol=body.all_same_symbol, page_x=body.page_x, page_y=body.page_y, reason=body.reason,
            user_id=str(current_user.id), candidates=open_items)
    except unplaced_labels.DismissalError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    if len(saved) >= unplaced_labels.MAX_DISMISSED:
        raise HTTPException(status_code=422, detail="対象外にした符号が多すぎます。不要な印を戻してから、やり直してください")
    settings = dict(project.settings or {})
    settings[unplaced_labels.SETTING_DISMISSED] = saved + [entry]
    project.settings = settings
    flag_modified(project, "settings")
    await db.flush()
    # 対象の表は projects なので、要再計算の印は立たない（面積は変わらない）。誰が・何を・なぜ、を記録に残す
    await log_operations(db, [build_entry(
        user_id=current_user.id, project_id=project.id, action_type="SETTINGS_UPDATE",
        target_table="projects", target_id=project.id, target_name=project.name,
        old_value=None, new_value={unplaced_labels.SETTING_DISMISSED: {"added": entry, "floor": floor.name}},
    )])
    return {"dismissed": entry}


@router.delete("/floors/{floor_id}/reading-review/dismissed/{dismissed_id}")
async def restore_label(
    floor_id: UUID,
    dismissed_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_floor_editable),
):
    """「対象外」の印を外して、候補へ戻す"""
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(status_code=403, detail="読取確認を変更する権限がありません")
    floor = await verify_floor_access(db, floor_id, org_id)
    project = await _project_for_update(db, floor.project_id)
    saved = unplaced_labels.saved_dismissed(project.settings)
    entry = next((item for item in saved if item["id"] == dismissed_id and item["floor_id"] == str(floor_id)), None)
    if entry is None:
        raise HTTPException(status_code=404, detail="対象外の印が見つかりません（画面を読み直してください）")
    settings = dict(project.settings or {})
    remaining = [item for item in saved if item is not entry]
    if remaining:
        settings[unplaced_labels.SETTING_DISMISSED] = remaining
    else:
        settings.pop(unplaced_labels.SETTING_DISMISSED, None)
    project.settings = settings
    flag_modified(project, "settings")
    await db.flush()
    await log_operations(db, [build_entry(
        user_id=current_user.id, project_id=project.id, action_type="SETTINGS_UPDATE",
        target_table="projects", target_id=project.id, target_name=project.name,
        old_value={unplaced_labels.SETTING_DISMISSED: {"removed": entry, "floor": floor.name}}, new_value=None,
    )])
    return {"restored": dismissed_id}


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
