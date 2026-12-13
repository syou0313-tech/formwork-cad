"""読取確認の画面へ渡す検査結果（2026-11-07）。検査の読み出しは、数量も部材も変えない。

2026-11-11（計画の追記 2 の確認 3-6）: 図面に符号があるのに部材になっていない符号に理由を付け、
人が「対象外にする」と決めた符号を案件の設定 dismissed_labels に残す（POST・DELETE）。面積は変えない。
"""
import asyncio
import hashlib
import unicodedata
from collections import defaultdict, OrderedDict
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import and_, or_, select, text
from sqlalchemy.orm import defer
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
from src.services.schedule_review import reading_schedule_messages
from src.services.operation_log_service import build_entry, log_operations
from src.services.reading_checks import overlay_from_grid_labels, overlay_from_members, run_checks
from src.services import unplaced_labels
from src.services.jww_preprocess_service import JwwPreprocessService
from src.services.reading_sources import ReviewSource, jww_words, page_box, region_boxes
from src.services.reading_overlaps import find_overlaps
from src.services.value_sources import unplaced_now

router = APIRouter()

_WORD_CACHE_SIZE = 8
_word_cache: "OrderedDict[tuple[str, int, str], list[dict]]" = OrderedDict()
_word_lock = asyncio.Lock()
_jww_lock = asyncio.Lock()
_jww_cache = OrderedDict()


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
        "source_bbox": member.source_bbox if page_box(member.source_bbox) else None,
        "ai_extracted": member.ai_extracted,
        "is_anchor": member.is_anchor, "parent_member_id": member.parent_member_id,
        "is_locked": member.is_locked, "is_locked_by_approval": member.is_locked_by_approval,
        "properties": member.properties, "bottom_face_policy": member.bottom_face_policy,
    }


async def _jww_text(drawing: Drawing, source: tuple[bytes, str]):
    # 文字位置だけを保存し、巨大な展開済み図形は保持しない。切り出し範囲が違っても原図の展開は共通。
    content, digest = source
    key = (str(drawing.id), digest)
    async with _jww_lock:
        if key not in _jww_cache:
            _jww_cache[key] = await run_in_threadpool(JwwPreprocessService.review_text, content)
            while len(_jww_cache) > _WORD_CACHE_SIZE:
                _jww_cache.popitem(last=False)
        _jww_cache.move_to_end(key)
        return _jww_cache[key]


async def _floor_page(db: AsyncSession, floor: Floor, floor_id: UUID, source_id: str | None = None) -> dict:
    """階内の全出所を列挙する。原図を開くのは選択中の一つだけ。下階へ移した柱は元の伏図の照合にも使う。"""
    rows = (await db.execute(select(Member).join(Floor, Floor.id == Member.floor_id).options(
        defer(Member.solid_geometry), defer(Member.net_geometry), defer(Member.geometry),
    ).where(
        Floor.project_id == floor.project_id, Member.is_deleted.is_not(True),
        or_(Member.floor_id == floor_id,
            and_(Member.ai_extracted["plan_floor_id"].astext == str(floor_id),
                 Member.type.in_(("COL", "WAL")),
                 Member.properties["copied_from_floor_id"].astext.is_(None))),
    ).order_by(Member.id))).scalars().all()
    members, manual = [], []
    groups, moved = defaultdict(list), defaultdict(list)
    for row in rows:
        member = {**_as_dict(row), "floor_id": getattr(row, "floor_id", floor_id),
                  "source_drawing_id": row.source_drawing_id, "source_page": row.source_page}
        origin = ReviewSource.for_member(member)
        if member["floor_id"] != floor_id:
            if origin is not None:
                moved[origin].append(member)
                groups.setdefault(origin, [])
            continue
        members.append(member)
        if origin is None:
            manual.append(member)
        else:
            groups[origin].append(member)

    # 同数の時も選択を安定させる。下階へ移って来た部材の出所は、その階の伏図より後ろ。
    origins = sorted(groups, key=lambda o: (o.plan_floor_id != str(floor_id), not o.drawing_id,
                                            -len(groups[o]), o.drawing_id or "", o.page, o.id))
    selected = next((o for o in origins if o.id == source_id), None)
    if source_id is not None and selected is None:
        raise HTTPException(409, "選択した取込元が変わりました。読取確認を再読み込みしてください")
    if selected is None and origins:
        selected = origins[0]

    ids = {UUID(o.drawing_id) for o in origins if o.drawing_id}
    drawings = {}
    if ids:
        result = await db.execute(select(Drawing).where(Drawing.id.in_(ids), Drawing.project_id == floor.project_id))
        for drawing in ([result.scalar_one_or_none()] if len(ids) == 1 else result.scalars().all()):
            if drawing is not None:
                drawings[str(drawing.id)] = drawing

    drawing_info, words, bounds = None, [], None
    drawing = drawings.get(selected.drawing_id) if selected else None
    page_members = groups[selected] if selected else []
    check_note, digest = None, None
    if not selected:
        check_note = "この階の取込元がないため、符号を照合できません。"
    elif selected.invalid:
        check_note = "取込時の頁または範囲を特定できません。"
    elif not drawing:
        check_note = "保管した原図が見つからないため、符号を照合できません。"
    elif (source := await _page_source(db, drawing, selected.page)) is None:
        check_note = "原図の内容または頁を確認できません。"
    elif selected.digest and source[1] != selected.digest:
        check_note = "取込時と現在の原図の内容が違うため、この原図とは照合できません。"
    else:
        digest = source[1]
        path = f"/api/projects/{floor.project_id}/drawings/{drawing.id}/pages/{selected.page}/image"
        drawing_info = {"id": str(drawing.id), "page": selected.page, "image_url": f"{path}?source_sha256={digest}"}
        if JwwPreprocessService.is_jww(source[0]):
            try:
                texts, bounds = await _jww_text(drawing, source)
                words = jww_words(texts, bounds, selected)
            except ValueError:
                check_note = "JWWの文字数や位置を確認できず、符号を照合できません。"
        elif selected.rectangles:
            check_note = "取込範囲と原図の形式が一致しないため、符号を照合できません。"
        else:
            words = await _page_words(db, drawing, selected.page, source=source)
    sources = []
    for origin in origins:
        doc = drawings.get(origin.drawing_id)
        boxes = []
        if (bounds and doc is drawing and not origin.invalid
                and (not origin.digest or origin.digest == digest)):
            boxes = region_boxes(origin, bounds)
        sources.append({
            "id": origin.id, "drawing_id": str(doc.id) if doc else None, "filename": doc.filename if doc else None,
            "page": origin.page or None, "region_count": len(origin.rectangles), "regions": boxes,
            "member_ids": [str(m["id"]) for m in groups[origin]], "moved_count": len(moved[origin]),
        })
    placed = [m for m in page_members if not unplaced_now(m)]
    overlay = (overlay_from_grid_labels(words, placed) or overlay_from_members(placed)) if drawing_info else None
    if not check_note:
        if selected.plan_floor_id != str(floor_id):
            check_note = "別の階から移した部材の原図です。符号の照合は元の伏図の階で行ってください。"
        elif not words:
            check_note = "この範囲に照合できる文字がありません。原図で符号を確認してください。"
        elif not overlay:
            check_note = "通り芯や読取位置から原図と部材を対応付けられず、符号を照合できません。"
    return {
        "members": members, "page_members": page_members, "placed": placed, "manual": manual,
        "moved": moved[selected] if selected else [], "sources": sources, "check_note": check_note,
        "drawing_info": drawing_info, "words": words, "overlay": overlay, "digest": digest,
        "drawing_id": str(drawing.id) if drawing else None, "page": selected.page if selected else None,
        "source_id": selected.id if selected else None, "partial": bool(selected and selected.rectangles),
        "jww_bounds": bounds,
        "other_sources": [member for o in origins if o != selected for member in groups[o]],
    }


async def _other_floor_names(db: AsyncSession, floor: Floor, floor_id: UUID) -> frozenset[str]:
    """ほかの階の部材の符号（符号表の無い案件で、参考に描かれた他の階の部材を候補から外すのに使う）"""
    names = (await db.execute(select(Member.name).join(Floor, Member.floor_id == Floor.id).where(
        Floor.project_id == floor.project_id, Member.floor_id != floor_id,
        Member.is_deleted.is_not(True)))).scalars().all()
    return frozenset(unicodedata.normalize("NFKC", name).strip() for name in names if name)


async def _missing_labels(db: AsyncSession, floor: Floor, context: dict, fallback: list[dict], schedule_rows) -> list[dict]:
    """図面に符号があるのに部材になっていない符号（理由つき）。

    符号表（断面リスト）のある案件は、符号表を使って頁の文字から拾い直す（unplaced_labels.schedule_labels）。
    符号表の無い案件は、これまでの候補（fallback＝reading_checks の結果）に理由を付けるだけ。
    """
    if context["check_note"]:
        return []
    if not schedule_rows:
        return unplaced_labels.with_reason(fallback)
    schedule_types = unplaced_labels.types_for_floor(
        schedule_rows, normalize_floor_scope(floor.name), FLOOR_SCOPE_COMMON, restrict_to_floor=True)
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
        context["placed"], context["words"], context["overlay"], schedule_types, grid_names,
        # 取込元が無い手入力は、コピーされた読取根拠で別の位置の符号を消さない。
        [*context["moved"], *({**m, "ai_extracted": None} for m in context["manual"])],
        partial=context["partial"], jww_bounds=context["jww_bounds"])


def _split_candidates(context: dict, candidates: list, project: Project, floor_id: UUID):
    saved = unplaced_labels.saved_dismissed(project.settings)
    # 以前の印は原図・頁の単位。範囲を選べなかった頃の印は、部分図には使わない。
    matching = [entry for entry in saved if (
        (entry.get("source_id") == context["source_id"] and entry.get("source_sha256") == context["digest"])
        if entry.get("source_id") else not context["partial"])]
    return unplaced_labels.split_dismissed(
        candidates, matching, str(floor_id), context["drawing_id"], context["page"])


async def _checks(db, floor, floor_id, context):
    other_names = await _other_floor_names(db, floor, floor_id)
    schedules = [row[0] for row in (await db.execute(select(MemberSchedule).where(
        MemberSchedule.project_id == floor.project_id))).all()]
    # 取込時に引き当てた断面の備考。端部と中央で断面が違う梁の照合用。
    by_id = {str(row.id): row.remarks for row in schedules if row.remarks}
    remarks = {}
    for member in context["members"]:
        ai = member.get("ai_extracted")
        evidence = ai.get("schedule_evidence") if isinstance(ai, dict) else None
        if isinstance(evidence, dict) and (remark := by_id.get(str(evidence.get("id")))):
            remarks[str(member["id"])] = remark
    checks = await run_in_threadpool(
        run_checks, context["members"], context["words"], context["overlay"], other_names,
        {str(member["id"]) for member in context["page_members"]}, remarks,
        context["placed"], [*context["manual"], *context["moved"]])
    for mid, message in (await run_in_threadpool(
            reading_schedule_messages, schedules, context["members"], floor.name)).items():
        checks["flags"][mid].append({"code": "SCHEDULE_REVIEW", "severity": "warn", "message": message, "field": None})
    candidates = await _missing_labels(db, floor, context, checks["missing_symbols"], schedules)
    return checks["flags"], unplaced_labels.annotate_other_sources(candidates, context["other_sources"])


@router.get("/floors/{floor_id}/reading-review")
async def reading_review(
    floor_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    source_id: str | None = None,
):
    floor = await verify_floor_access(db, floor_id, org_id)
    context = await _floor_page(db, floor, floor_id, source_id)
    members, page_members = context["members"], context["page_members"]
    flags, candidates = await _checks(db, floor, floor_id, context)
    open_items, dismissed = _split_candidates(context, candidates, floor.project, floor_id)
    overlaps = await run_in_threadpool(find_overlaps, members)
    flagged = set()
    for item in overlaps:
        for mid in item["member_ids"]:
            if (mid, item["basis"]) not in flagged:
                flags[mid].append({"code": "POSSIBLE_DUPLICATE", "severity": "warn",
                                   "message": item["reason"], "field": None})
                flagged.add((mid, item["basis"]))
    return {"drawing": context["drawing_info"], "overlay": context["overlay"],
            "quantity_basis": floor.project.quantity_basis,
            "sources": context["sources"], "source_id": context["source_id"], "check_note": context["check_note"],
            "source_sha256": context["digest"], "overlaps": overlaps, "flags": flags, "missing_symbols": open_items,
            "candidates_sha256": unplaced_labels.candidates_digest(open_items),
            # 人が「対象外にする」と決めた符号（理由つき。戻せる）と、理由ごとの件数
            "dismissed_symbols": dismissed,
            # checked: 調べられたか（頁の文字があり、図面と部材の対応付けが作れて、部材がある時だけ）。
            # 偽の時の 0 件は「無い」ではなく「調べられなかった」
            "missing_summary": unplaced_labels.summary(
                open_items, dismissed, checked=context["check_note"] is None),
            "dismiss_reasons": unplaced_labels.DEFAULT_DISMISS_REASON,
            "page_member_ids": [str(member["id"]) for member in page_members],
            # 「AI で試す範囲を選ぶ」を使える環境か。使えない環境では画面に出さない（開発中の文言を見せない・2026-11-24）
            "local_trial_available": app_settings.LOCAL_TRIAL_LIVE_ENABLED}


class DismissLabelBody(BaseModel):
    """部材になっていない符号を「対象外にする」（理由は必須）"""
    model_config = ConfigDict(extra="forbid")

    symbol: str
    reason: str
    source_id: str | None = None
    source_sha256: str | None = None
    candidates_sha256: str | None = None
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


async def _locked_page(db: AsyncSession, floor: Floor, source_id: str | None):
    """追加と対象外を同じ案件のロックで直列化し、先に確定した候補を取り直す。"""
    project = await _project_for_update(db, floor.project_id)
    # 自動開始した取引は AsyncSession 側に代理オブジェクトがない。同期側の同一性だけ調べる。
    transaction = db.sync_session.get_transaction()
    context = await _floor_page(db, floor, floor.id, source_id)
    if transaction is None or db.sync_session.get_transaction() is not transaction:
        # 旧図面の再検証でメタ情報が保存されると案件のロックが外れる。
        raise HTTPException(409, "原図の情報が更新されました。読取確認を再読み込みしてください")
    return project, context


async def verify_unplaced_additions(db, floor, members, source_id, source_sha256, candidates_sha256):
    """二人が同じ拾い漏れを開いても、先に足した位置にはもう一度足さない。"""
    changed = "原図か未登録の符号が変わりました。読み直してから追加してください"
    if not (source_id and source_sha256 and candidates_sha256 and members):
        raise HTTPException(409, changed)
    project, context = await _locked_page(db, floor, source_id)
    if context["digest"] != source_sha256:
        raise HTTPException(409, changed)
    _, candidates = await _checks(db, floor, floor.id, context)
    available, _ = _split_candidates(context, candidates, project, floor.id)
    if candidates_sha256 != unplaced_labels.candidates_digest(available):
        raise HTTPException(409, changed)
    positions = {(item["symbol"], item["x"], item["y"]) for item in available}
    for member in members:
        point = member.name, member.pos_x, member.pos_y
        if point not in positions:
            raise HTTPException(409, changed)
        positions.remove(point)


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

    今の候補にある符号・位置だけを受ける。all_same_symbol なら、選択した取込元の同じ符号をまとめて対象外にする。
    """
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(status_code=403, detail="読取確認を変更する権限がありません")
    floor = await verify_floor_access(db, floor_id, org_id)
    project, context = await _locked_page(db, floor, body.source_id)
    if body.source_sha256 is not None and body.source_sha256 != context["digest"]:
        raise HTTPException(409, "表示した原図が変わりました。読取確認を再読み込みしてください")
    if not body.source_id and len(context["sources"]) > 1:
        raise HTTPException(409, "複数の取込元があります。取込元を選び直してください")
    _, candidates = await _checks(db, floor, floor_id, context)
    saved = unplaced_labels.saved_dismissed(project.settings)
    open_items, _ = _split_candidates(context, candidates, project, floor_id)
    # 旧画面の互換性を保ち、原図の版を送る画面ではまとめての操作に表示時の候補を必須とする。
    if body.candidates_sha256 is not None or (body.all_same_symbol and body.source_sha256 is not None):
        if body.candidates_sha256 != unplaced_labels.candidates_digest(open_items):
            raise HTTPException(409, "表示した符号の候補が変わりました。読取確認を再読み込みしてください")
    try:
        entry = unplaced_labels.new_dismissal(
            floor_id=str(floor_id), drawing_id=context["drawing_id"], page=context["page"], symbol=body.symbol,
            all_same_symbol=body.all_same_symbol, page_x=body.page_x, page_y=body.page_y, reason=body.reason,
            user_id=str(current_user.id), candidates=open_items, source_id=context["source_id"])
    except unplaced_labels.DismissalError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    entry.update(source_sha256=context["digest"], partial=context["partial"])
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
