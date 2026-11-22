"""壁の答えから作る壁を、計算の前に部材として DB に入れる（段A の A-3 の後半・2026-11-19・計画
`docs/plans/2026-11-19-rules-first-plan.md`）。

決めるのは `wall_answer_sync.plan_answered_walls`（DB に触れない）。ここは材料を今の DB から読み、段取りどおりに
作る・直す・消すだけを行い、操作の記録と同じ取引で確定する（`log_operations` が commit し、要再計算の印も立てる）。

決め:
- 案件の行に鍵を取ってから読む（答えの保存・見張りの「直す」と同時に動かない）。印 ``wall_answer`` の付いた部材は
  行の鍵を取ってから読み、鍵を掛けた・人が直した・人が消した物を確かめてから触る（段取りの ``held``）。
- 承認済みの案件は触らない（``approved``）。答えも印の付いた部材も無い案件は何も読まない（``none``・ほかの案件の
  計算の流れを変えない）。
- 材料: 階の高さ、案件の部材（印の付いた部材は開口も）、最下階の柱の決め（積算式 A と同じ `project_decisions` の
  ``frozen_as_recorded``）の延ばし、今の図面の記録のうち壁の材料が今と同じ物（`current_records` かつ `wall_stale`
  でない物＝読む仕事・見張りと同じ入口）、取込の頁の対応（`wall_materials`）。
- 作る部材: 種類 WAL・未確認・印 ``wall_answer``（区間の鍵・指紋・頁・内法）・開口は 1 つ（種類 OTHER・名前
  「壁の答えの開口」）。印の付いた部材の開口は、この処理の物として作り直す（人が開口を足したい壁は、鍵を掛けるか
  直してから足す＝段取りが触らない）。消す時は部材ごと消す（開口も消える）。
- 作った図面の記録が古い・無い間（読み直し待ち）は、答えから作った壁を消さずに据え置き、数を結果（``stale_kept``）と
  見張りの記録（理由 ``record_stale``）に出す（2026-11-21 C1 (2)。読みの版を上げると全部の図面が読み直し待ちになる）。
- 聞く区間・今の区間に無い答えは消さずに数を返す（計算の結果に残す・黙って捨てない）。階 × 理由ごとの件数と㎡の
  見込みを案件の設定の保護するキー ``wall_answer_asks`` に残し、見張りが疑いにする（`watches/wall_answer_asks.py`・
  段A の A-5）。中身が変わった時だけ書き、数量の入力ではないので要再計算の印は立てない。
"""
from __future__ import annotations

import collections
from typing import Any
from uuid import UUID

from geoalchemy2 import WKTElement
from shapely.geometry import box
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.db.models import Drawing, Floor, Member, Opening, Project
from src.services.calculation_constants import resolve_small_opening_threshold
from src.services.formwork_classification_service import DEFAULT_FORMWORK_TYPE, FormworkClassificationService
from src.services.operation_log_service import build_entry, log_operations, member_snapshot
from src.services.wall_answer_sync import MARK, WALL_TYPE, plan_answered_walls
from src.services.wall_answers import saved_answers
from src.services.watches.wall_answer_asks import SETTING_ASKS, record_from, saved_record

APPROVED_STATUS = "approved"           # api/deps.APPROVED_STATUS と同じ値（service から api を読まない）
OPENING_TYPE = "OTHER"
OPENING_NAME = "壁の答えの開口"
NOTE = "壁の区間への答えから、計算の前に作った壁（段A）"
SHIFT_TOL = 1e-6


def member_row(member: Member, with_openings: bool) -> dict[str, Any]:
    row = {"id": str(member.id), "type": member.type, "floor_id": str(member.floor_id), "width": member.width,
           "depth": member.depth, "height": member.height, "pos_x": member.pos_x, "pos_y": member.pos_y,
           "pos_z": member.pos_z, "is_deleted": bool(member.is_deleted),
           "is_locked": bool(member.is_locked) or bool(member.is_locked_by_approval),
           "properties": member.properties}
    if with_openings:
        row["openings"] = [{"offset_x": o.offset_x, "offset_z": o.offset_z, "width": o.width, "height": o.height}
                           for o in member.openings]
    return row


async def load_drawing_inputs(db: AsyncSession, project_id: UUID, settings: dict | None
                              ) -> tuple[dict[str, dict], dict[str, dict[int, dict]], dict[str, float], set[str]]:
    """今の図面の記録（壁の材料が今と同じ物）・取込の頁の対応・最下階の柱の延ばし（m）と、読み直し待ちの図面の id
    （案件にあるのに今の記録が無い＝まだ読んでいない・読めなかった・壁の材料が古い）を読む（読むだけ）"""
    from src.services.lowest_column_records import project_decisions
    from src.services.watches.drawing_words import current_records, wall_materials, wall_stale

    frames, schedule = await wall_materials(db, project_id)
    drawings = (await db.execute(select(Drawing.id, Drawing.content_sha256)
                                 .where(Drawing.project_id == project_id))).all()
    current, _unread, _failed = current_records(
        [{"id": str(d.id), "content_sha256": d.content_sha256} for d in drawings], settings)
    records = {drawing_id: record for drawing_id, record in current.items()
               if not wall_stale(record, frames.get(drawing_id), schedule)}
    decisions, _setting, _choices = await project_decisions(db, project_id, settings, frozen_as_recorded=True)
    shifts = {member_id: d.original_bottom - d.bottom for member_id, d in decisions.items()
              if abs(d.original_bottom - d.bottom) > SHIFT_TOL}
    pending = {str(d.id) for d in drawings} - set(records)
    return records, frames, shifts, pending


def _footprint(values: dict[str, float]) -> WKTElement:
    x, y, w, d = values["pos_x"], values["pos_y"], values["width"], values["depth"]
    return WKTElement(box(x - w / 2, y - d / 2, x + w / 2, y + d / 2).wkt, srid=0)


def _opening(member_id: UUID, opening: dict[str, float]) -> Opening:
    return Opening(member_id=member_id, type=OPENING_TYPE, name=OPENING_NAME, shape="rect",
                   offset_x=opening["offset_x"], offset_z=opening["offset_z"],
                   width=opening["width"], height=opening["height"])


def _set_values(member: Member, item: dict[str, Any]) -> None:
    values = item["values"]
    for key, value in values.items():
        setattr(member, key, value)
    member.floor_id = UUID(item["floor_id"])
    member.name = item["name"][:100]
    member.geometry = _footprint(values)
    member.properties = {**(member.properties or {}), MARK: item["mark"]}
    member.is_confirmed = False


def summary(plan: dict[str, Any], answers: int) -> dict[str, Any]:
    asks = collections.Counter(str(item.get("code") or "?") for item in plan["asks"])
    held = collections.Counter(item["why"] for item in plan["held"])
    stale = plan.get("stale") or []
    deleted = collections.Counter(item["why"] for item in plan["delete"])
    return {"status": "synced", "answers": answers, "created": len(plan["create"]), "updated": len(plan["update"]),
            "deleted": len(plan["delete"]), "deleted_why": dict(deleted), "kept": len(plan["keep"]),
            "held": len(plan["held"]), "held_why": dict(held),
            # 作った図面の記録が古い・無い（読み直し待ち）ので据え置いた壁の数（C1 (2)）
            "stale_kept": len(stale), "asks": len(plan["asks"]), "asks_by": dict(asks),
            # 既にある壁で数えた区間（作らない・A-4）の数と、答えの形の片面の面積の和（m²）
            "covered": len(plan.get("covered", [])),
            "covered_m2": round(sum(item["cover"]["target_m2"] for item in plan.get("covered", [])), 2),
            "unmatched": len(plan["unmatched"]), "pages": plan["pages"],
            "changed": bool(plan["create"] or plan["update"] or plan["delete"])}


async def sync_answered_walls(db: AsyncSession, project_id: UUID | str) -> dict[str, Any]:
    """答えの区間から壁の部材を作る・直す・消す（決めは模組の説明）。変えた時は確定まで行う。戻り値は数の要約
    （``changed`` が真なら部材を変えた）。変えなかった時も取引を閉じる（案件の行の鍵を放す）"""
    pid = project_id if isinstance(project_id, UUID) else UUID(str(project_id))
    # 鍵の順は部材 → 案件の行（部材を直す入口は部材を書いてから記録で案件の行に要再計算の印を書く。逆の順で取ると、
    # 印の付いた壁を人が直すのと計算の始まりが重なった時に行き詰まる・2026-11-19 レビュー）
    marked = (await db.execute(
        select(Member).join(Floor, Member.floor_id == Floor.id)
        .where(Floor.project_id == pid, Member.properties.has_key(MARK))
        .options(selectinload(Member.openings)).with_for_update(of=Member)
        .execution_options(populate_existing=True))).scalars().all()
    project = (await db.execute(select(Project).where(Project.id == pid).with_for_update())).scalar_one_or_none()
    if project is None:
        await db.rollback()
        return {"status": "no_project", "changed": False}
    settings = project.settings or {}
    if settings.get("status") == APPROVED_STATUS:
        await db.rollback()
        return {"status": "approved", "changed": False}
    answers = saved_answers(settings)
    if not answers and not marked:
        if saved_record(settings) is not None:
            # 答えが全部消えた → 作れなかった区間の記録も消す（古い疑いを残さない・数量は変わらないので印は立てない）
            project.settings = {k: v for k, v in settings.items() if k != SETTING_ASKS}
            await db.commit()
            return {"status": "none", "changed": False, "asks_record": "cleared"}
        await db.rollback()
        return {"status": "none", "changed": False}

    floors = (await db.execute(select(Floor.id, Floor.elevation).where(Floor.project_id == pid))).all()
    elevations = {str(f.id): float(f.elevation) for f in floors}
    marked_ids = {m.id for m in marked}
    query = select(Member).join(Floor, Member.floor_id == Floor.id).where(Floor.project_id == pid)
    if marked_ids:
        query = query.where(Member.id.not_in(marked_ids))
    others = (await db.execute(query)).scalars().all()
    rows = [member_row(m, True) for m in marked] + [member_row(m, False) for m in others]
    records, frames, shifts, pending = await load_drawing_inputs(db, pid, settings)
    plan = plan_answered_walls(answers=answers, elevations=elevations, members=rows, shifts=shifts,
                               records=records, frames=frames, pending_drawings=pending,
                               opening_threshold=resolve_small_opening_threshold(settings))
    out = summary(plan, len(answers))
    # 作れなかった区間の記録（段A の A-5）。中身が変わった時だけ設定を書く（数量の入力ではないので要再計算の印は立てない）
    record = record_from(plan)
    record_changed = record != saved_record(settings)
    if record_changed:
        rest = {k: v for k, v in settings.items() if k != SETTING_ASKS}
        project.settings = {**rest, SETTING_ASKS: record} if record is not None else rest
        out["asks_record"] = "written" if record is not None else "cleared"
    if not out["changed"]:
        if record_changed:
            await db.commit()
        else:
            await db.rollback()
        return out

    by_id = {str(m.id): m for m in marked}
    entries: list[dict] = []
    made: list[tuple[Member, dict[str, Any]]] = []
    for item in plan["create"]:
        values = item["values"]
        member = Member(floor_id=UUID(item["floor_id"]), type=WALL_TYPE, is_confirmed=False, is_locked=False,
                        is_deleted=False, formwork_type=DEFAULT_FORMWORK_TYPE.value,
                        location_type=FormworkClassificationService.location_type_for(WALL_TYPE).value,
                        **{k: values[k] for k in ("width", "depth", "height", "pos_x", "pos_y", "pos_z")})
        member.name = item["name"][:100]
        member.geometry = _footprint(values)
        member.properties = {MARK: item["mark"]}
        made.append((member, item))
    db.add_all([member for member, _item in made])
    await db.flush()
    for member, item in made:
        if item["opening"]:
            db.add(_opening(member.id, item["opening"]))
        entries.append(build_entry(user_id=None, project_id=pid, action_type="INSERT", target_table="members",
                                   target_id=member.id, target_name=member.name, old_value=None,
                                   new_value=member_snapshot(member), ai_instruction=NOTE))
    for item in plan["update"]:
        member = by_id[item["id"]]
        before = member_snapshot(member)
        for opening in list(member.openings):
            await db.delete(opening)
        _set_values(member, item)
        if item["opening"]:
            db.add(_opening(member.id, item["opening"]))
        entries.append(build_entry(user_id=None, project_id=pid, action_type="UPDATE", target_table="members",
                                   target_id=member.id, target_name=member.name, old_value=before,
                                   new_value=member_snapshot(member), ai_instruction=NOTE))
    for item in plan["delete"]:
        member = by_id[item["id"]]
        entries.append(build_entry(user_id=None, project_id=pid, action_type="DELETE", target_table="members",
                                   target_id=member.id, target_name=member.name, old_value=member_snapshot(member),
                                   new_value=None, ai_instruction=f"{NOTE}（{item['why']}）"))
        await db.delete(member)
    await db.flush()
    await log_operations(db, entries)
    out["created_ids"] = [str(member.id) for member, _item in made]
    return out
