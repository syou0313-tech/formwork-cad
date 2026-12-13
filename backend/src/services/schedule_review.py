"""保存済みの伏図と現在の断面表を照合し、確認した差分だけを採用する。"""
import hashlib
import json
import math
from collections import defaultdict
from collections.abc import Callable
from types import SimpleNamespace
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from src.db.models import Floor, Member, MemberSchedule
from src.db.queries.spatial_queries import UPDATE_MEMBER_FOOTPRINT_FROM_PARAMS
from src.services.figure_value_fill import _shape_is_box
from src.services.import_reading_adoption import BEAM_TYPES
from src.services.import_value_contract import with_import_contract
from src.services.member_change_rules import changed_values
from src.services.member_evidence_review import clear_reviewer_checks, invalidate_evidence_resolutions
from src.services.member_input_requirements import DIMENSION_LABELS_JA, missing_required_dimensions
from src.services.member_input_review import input_fingerprint
from src.services.member_schedule_service import MemberScheduleService, normalize_floor_scope
from src.services.operation_log_service import build_entry, member_snapshot


def _object(value) -> dict:
    return value if isinstance(value, dict) else {}


def _section_changes(member: Member, match: dict) -> tuple[dict, str | None]:
    """保存後の梁と壁は、平面の片方の軸にスパンを持つ。断面 D で潰さない。"""
    listed = match["_schedule_evidence"]["dimensions_m"]
    width, depth = listed["width"], listed["depth"]
    required = [width] if member.type in ("SLB", "WAL") else [width, depth]
    if any(v is None or not math.isfinite(v) or v <= 0 for v in required):
        return {}, "断面リストの寸法が不足しています。幅・せい、または厚さを確認してください。"
    if member.type in BEAM_TYPES:
        evidence = _object(member.ai_extracted.get("input_evidence"))
        direction = _object(evidence.get("placement")).get("direction")
        if not member.depth and "length" in (evidence.get("unresolved_fields") or []):
            # apply_span_from_length は長さを読めない梁を幅 b × 0 で保存する。
            axis = "width"
        elif direction in ("X", "Y"):
            axis = "depth" if direction == "X" else "width"
        else:
            return {}, "梁の向きが不明です。読取確認で長さと幅の向きを確認してください。"
        proposed = {axis: width, "height": depth, "type": match["type"]}
    elif member.type == "SLB":
        proposed = {"height": match["height"]}
    elif member.type == "WAL":
        if (member.width or 0) == (member.depth or 0) or width >= max(member.width or 0, member.depth or 0):
            return {}, "壁の厚さの向きが不明です。読取確認で長さと厚さを確認してください。"
        proposed = {"width": match["width"], "depth": match["depth"]}
    else:
        proposed = {"width": width, "depth": depth}
    return changed_values(member, proposed), None


def reading_schedule_messages(rows, members: list[dict], floor: str) -> dict[str, str]:
    """現在の断面表との食い違いだけを読取確認にも表示する。採用・上書きは行わない。

    伏図上の部材と現在の断面表の対応・向きは、断面をあとから適用する時と同じ処理で調べる。
    原図の頁番号は伏図と断面リストで別々。現在の値は確認済み・手修正済みも比較に含める。
    """
    selected = [m for m in members if m.get("type") in ("COL", "WAL", "FND", "SLB", *BEAM_TYPES)
                and "dxf_import" not in _object(m.get("properties"))]
    lookups = [{k: m.get(k) for k in ("name", "type", "width", "depth", "height")} for m in selected]
    MemberScheduleService.apply_rows(rows, lookups, floor)
    messages = {}
    for member, match in zip(selected, lookups, strict=True):
        mid = str(member["id"])
        ai = _object(member.get("ai_extracted"))
        status = match.get("_schedule_status")
        if status == "unresolved_floor":
            others = "・".join(match["_schedule_other_scopes"])
            messages[mid] = f"断面は他階（{others}）だけに登録されています。この階の断面を確認してください。"
        elif status in ("type_mismatch", "steel"):
            conflict = match["_schedule_conflict"]
            page = f"・{conflict['page']}頁" if conflict.get("page") else ""
            cause = "鉄骨です。型枠の対象か確認してください。" if status == "steel" else "部材の種類が違います。"
            messages[mid] = f"断面リスト（{conflict['scope']}{page}）では{cause}"
        elif status == "matched":
            evidence = match["_schedule_evidence"]
            page = f"・{evidence['source_page']}頁" if evidence.get("source_page") else ""
            label = f"断面リスト（{evidence['floor_scope']}{page}・{evidence['symbol']}）"
            changes, problem = _section_changes(SimpleNamespace(**{**member, "ai_extracted": ai}), match)
            if problem:
                messages[mid] = f"{label}との照合を保留しました。{problem}"
            elif changes:
                section = evidence["dimensions_m"]
                shown = "×".join(f"{v * 1000:g}" for v in (section["width"], section["depth"]) if v)
                messages[mid] = f"{label}の断面は{shown} mmです。登録した寸法・種類と照合してください。"
        elif ai.get("schedule_evidence") or ai.get("schedule_status") == "matched":
            messages[mid] = "取込時に使った断面が現在の断面リストに見つかりません。階と符号を確認してください。"
    return messages


def _blocked_reason(member: Member, changes: dict) -> str | None:
    if {"width", "depth"} & changes.keys() and not _shape_is_box(member):
        return "原図の輪郭を保つため、読取確認で形状と寸法を確認してください。"
    if "height" in changes:
        ai = member.ai_extracted
        evidence = _object(ai.get("input_evidence"))
        reference = _object(evidence.get("level")).get("reference")
        if (reference in ("top", "bottom") or evidence.get("variable_height") is not None
                or ai.get("level_source") in ("floor_top", "floor_bottom", "basis_candidate_top")):
            return "中心の高さも変わるため、読取確認で高さの基準と断面を一緒に確認してください。"
    return None


def _review_item(member: Member, floor: str, match: dict) -> dict | None:
    ai = member.ai_extracted
    props = _object(member.properties)
    conflict = match.get("_schedule_conflict") or {}
    item = {
        "id": str(member.id), "name": member.name, "floor": floor, "page": member.source_page,
        "scope": match.get("_schedule_scope", conflict.get("scope")),
        "symbol": match.get("_schedule_symbol", conflict.get("symbol")),
        "schedule_page": (match.get("_schedule_evidence") or {}).get("source_page", conflict.get("page")),
        "current": {field: getattr(member, field) for field in ("type", "width", "depth", "height")},
        "changes": {}, "token": None,
    }
    status = match.get("_schedule_status")
    if status == "steel":
        return {**item, "status": "steel", "message": "断面リストでは鉄骨です。部材を残しています。型枠の対象か確認してください。"}
    if status == "type_mismatch":
        return {**item, "status": "conflict", "message": "伏図と断面リストの部材種別が異なります。"}
    if status == "unresolved_floor":
        others = "・".join(match["_schedule_other_scopes"])
        return {**item, "status": "missing", "message": f"この階と共通の断面がありません。他階の登録は {others} です。"}
    missing = missing_required_dimensions(member.type, member.width, member.depth, member.height)
    if status != "matched":
        if not (missing or ai.get("schedule_status") == "matched" or ai.get("schedule_evidence")):
            return None
        return {**item, "status": "missing", "message": "対応する断面が見つかりません。階・符号と断面リストを確認してください。"}

    changes, problem = _section_changes(member, match)
    if problem:
        return {**item, "status": "missing", "message": problem}
    evidence = match["_schedule_evidence"]
    if not changes and ai.get("schedule_evidence") == evidence:
        if not missing:
            return None
        fields = "・".join(DIMENSION_LABELS_JA[key] for key in missing)
        return {**item, "status": "missing", "message": f"断面は一致しています。読取確認で{fields}を補ってください。"}
    item["changes"] = changes
    if (member.is_confirmed or member.is_locked or member.is_locked_by_approval
            or props.get("human_modified") or props.get("input_confirmation") or member.review_source == "human"):
        return {**item, "status": "protected", "message": "確認済み・ロック済み・手修正済みの値を保護しています。"}
    if ai.get("input_evidence") is not None and not isinstance(ai["input_evidence"], dict):
        return {**item, "status": "conflict", "message": "読取根拠を確認できません。読取確認で原図と照合してください。"}
    blocked = _blocked_reason(member, changes)
    if blocked:
        return {**item, "status": "conflict", "message": blocked}
    # 利用者が見た部材、断面、実際に変える値の三つを照合する。クライアントから寸法は受け取らない。
    snapshot = [input_fingerprint(member), floor, evidence, changes]
    token = hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()
    message = "不足している寸法を反映できます。" if missing else "断面リストと異なります。"
    if not changes:
        message = "寸法は同じです。断面の根拠を更新できます。"
    return {**item, "status": "candidate", "message": message, "token": token}


async def _comparisons(db: AsyncSession, project_id: UUID, dimension_max: Callable[[str, str], float],
                       selected: dict[UUID, str] | None = None):
    schedules = select(MemberSchedule).where(MemberSchedule.project_id == project_id)
    members = (
        select(Member, Floor.name).join(Floor, Floor.id == Member.floor_id)
        .options(defer(Member.solid_geometry), defer(Member.net_geometry))
        .where(Floor.project_id == project_id, Member.is_deleted.is_not(True),
               Member.type.in_(("COL", "WAL", "FND", "SLB", *BEAM_TYPES)))
    )
    if selected is not None:
        schedules = schedules.order_by(MemberSchedule.id).with_for_update(read=True)
        members = members.where(Member.id.in_(selected)).order_by(Member.id).with_for_update()
    else:
        members = members.order_by(Floor.elevation, Floor.name, Member.name, Member.source_page, Member.id)
    rows = (await db.scalars(schedules.execution_options(populate_existing=True))).all()
    by_floor = defaultdict(list)
    for member, floor in (await db.execute(members.execution_options(populate_existing=True))).all():
        if not isinstance(member.ai_extracted, dict) or not member.ai_extracted or "dxf_import" in (member.properties or {}):
            continue
        by_floor[floor].append(member)
    for floor, group in by_floor.items():
        lookups = [{"name": m.name, "type": m.type, "width": m.width, "depth": m.depth,
                    "confidence": m.confidence_score} for m in group]
        MemberScheduleService.apply_rows(rows, lookups, floor)
        for member, match in zip(group, lookups, strict=True):
            item = _review_item(member, floor, match)
            if item:
                if item["token"] and any(
                    value > dimension_max(match["type"], field) for field, value in item["changes"].items()
                    if field in ("width", "depth", "height")
                ):
                    item.update(status="conflict", token=None, message="部材の寸法の上限を超えています。単位と値を確認してください。")
                yield member, match, item


async def preview_schedule(db: AsyncSession, project_id: UUID, dimension_max: Callable[[str, str], float]) -> list[dict]:
    return [item async for _, _, item in _comparisons(db, project_id, dimension_max)]


def _adopt(member: Member, match: dict, item: dict) -> None:
    for field, value in item["changes"].items():
        setattr(member, field, value)
    member.needs_review = True
    member.review_reason = "断面リストを反映しました。原図と寸法・位置を照合してください。"
    member.confidence_score = match["confidence"]
    # 伏図の読取値と以前の判断は証跡として保持し、現在の断面の根拠と導出値を更新する。
    ai = dict(member.ai_extracted)
    ai.update({key: match["_" + key] for key in (
        "schedule_symbol", "schedule_scope", "schedule_scope_source", "schedule_status", "schedule_evidence")})
    ai["schedule_floor_requested"] = normalize_floor_scope(item["floor"])
    ai["input_review_reason"] = member.review_reason
    ai["derived"] = {**_object(ai.get("derived")), **{
        field: value for field, value in item["changes"].items() if field in ("width", "depth", "height")
    }}
    if "height" in item["changes"]:
        ai["height_source"] = "section_depth" if member.type in BEAM_TYPES else "declared"
    member.ai_extracted = ai
    invalidate_evidence_resolutions(member)
    clear_reviewer_checks(member)
    member.properties = with_import_contract(member)


def _audit(member: Member) -> dict:
    fields = ("type", "width", "depth", "height", "confidence_score", "needs_review", "review_reason")
    return {**member_snapshot(member, fields), "schedule_evidence": member.ai_extracted.get("schedule_evidence")}


async def apply_schedule(db: AsyncSession, project_id: UUID, actor: UUID, selected: dict[UUID, str],
                         dimension_max: Callable[[str, str], float]) -> tuple[set[UUID], list[dict]]:
    """選択した部材全件をロックしてから再照合する。1件でも変われば何も保存しない。"""
    matches = [entry async for entry in _comparisons(db, project_id, dimension_max, selected)]
    if len(matches) != len(selected) or any(
        item["token"] != selected[member.id] for member, _, item in matches
    ):
        raise HTTPException(409, "部材または断面リストが変わりました。最新の差分を確認して選び直してください。")

    logs = []
    shape_ids = set()
    footprint_ids = []
    for member, match, item in matches:
        before = _audit(member)
        _adopt(member, match, item)
        if item["changes"]:
            shape_ids.add(member.id)
        if {"width", "depth"} & item["changes"].keys():
            footprint_ids.append(str(member.id))
        logs.append(build_entry(
            user_id=actor, project_id=project_id, target_table="members", target_id=member.id,
            target_name=member.name, action_type="SCHEDULE_APPLY",
            old_value=before, new_value=_audit(member),
        ))
    await db.flush()
    if footprint_ids:
        await db.execute(UPDATE_MEMBER_FOOTPRINT_FROM_PARAMS, {"ids": footprint_ids})
    return shape_ids, logs
