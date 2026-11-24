"""AI の費用の上限で止めた取込を、止めた頁から続ける（2026-11-25・作業指示書 W2-b）。

止めた取込の記録（background_tasks.result.cost_limit）に、続けるのに要る物だけを残す: 図面・頁・置き換えの扱い・
もう置き換え済みの階・まだの階の部材の数。続ける時は、止めた頁だけの新しい一括取込にする（済んだ頁は読み直さない）。
"""
from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import BackgroundTask, Floor, Member, Project, TaskStatus
from src.services.ai_spend import LIMIT_NAMES, AISpendGuard

IMPORT_TASK_NAMES = ("ai-import-{}", "ai-import-batch-{}")


async def floor_member_counts(db: AsyncSession, floor_ids: list[str]) -> dict[str, int]:
    ids = [UUID(str(value)) for value in floor_ids]
    if not ids:
        return {}
    rows = (await db.execute(
        select(Member.floor_id, func.count()).where(Member.floor_id.in_(ids), Member.is_deleted.is_(False))
        .group_by(Member.floor_id))).all()
    counts = {str(floor_id): count for floor_id, count in rows}
    return {str(value): counts.get(str(value), 0) for value in ids}


async def stopped_import(db: AsyncSession, spend: AISpendGuard, *, drawing_id, mode: str, default_floor_id,
                         pages: list[dict], stops: list[dict] | None = None,
                         replaced_floors: set[str] | None = None) -> dict | None:
    """止めた取込の記録に足す欄。保管した図面からの取込だけ（都度の読み込みは、図面をもう一度選ぶ）"""
    stops = stops if stops is not None else [info for info in [spend.stop_info()] if info]
    if not stops or not pages or drawing_id is None:
        return None
    # いくつかの段で止まっていれば、一番外の段（1 日 > 取込 > 頁 > 要求）を出す
    widest = max(stops, key=lambda info: list(LIMIT_NAMES).index(info["limit"]))
    replaced = set(replaced_floors or ())
    waiting = [] if mode == "append" else sorted({
        str(page.get("floor_id") or default_floor_id) for page in pages if page.get("role") == "FLOOR_PLAN"} - replaced)
    return {**widest, "pages": pages, "drawing_id": str(drawing_id), "mode": mode,
            "default_floor_id": str(default_floor_id), "replaced_floors": sorted(replaced),
            "floor_members": await floor_member_counts(db, waiting), "multiplier": spend.multiplier}


def names_for(project_id: UUID) -> list[str]:
    return [name.format(project_id) for name in IMPORT_TASK_NAMES]


def dispatched():
    """処理の待ちに入った取込（キューへ入れられなかった依頼は、取込をしていないので数えない）"""
    return func.coalesce(BackgroundTask.result["error_code"].astext, "") != "E_TASK_DISPATCH"


class ResumeConflict(ValueError):
    """続けられない（理由は日本語）"""


async def resume_plan(db: AsyncSession, project_id: UUID, organization_id: UUID, task_id: UUID) -> tuple[BackgroundTask, dict]:
    """続きの取込の計画。案件の行を押さえ、同じ取込の二重の続行・取込中・止めた後に変わった階を断る"""
    await db.execute(select(Project.id).where(Project.id == project_id).with_for_update())
    names = names_for(project_id)
    task = (await db.execute(select(BackgroundTask).where(
        BackgroundTask.id == task_id, BackgroundTask.organization_id == organization_id,
        BackgroundTask.name.in_(names)).with_for_update().execution_options(populate_existing=True))).scalar_one_or_none()
    stop = (task.result or {}).get("cost_limit") if task is not None else None
    if not stop:
        raise LookupError("費用の上限で止めた取込が見つかりません")
    continued = stop.get("continued_task_id")
    if continued and (await db.execute(select(BackgroundTask.id).where(
            BackgroundTask.id == UUID(continued), dispatched()))).scalar_one_or_none() is not None:
        raise ResumeConflict("この取込の続きは、もう始めています")
    latest = (await db.execute(select(BackgroundTask.id).where(
        BackgroundTask.name.in_(names), BackgroundTask.organization_id == organization_id, dispatched())
        .order_by(BackgroundTask.created_at.desc(), BackgroundTask.id).limit(1))).scalar_one()
    if latest != task.id:
        raise ResumeConflict("止めた後に、別の取込をしています。図面の取り込みの画面から、読み取る頁を選び直してください")
    if task.status not in (TaskStatus.COMPLETED, TaskStatus.FAILED):
        raise ResumeConflict("取込がまだ動いています。終わってから続けてください")
    floors = {str(value) for value in (await db.execute(
        select(Floor.id).where(Floor.project_id == project_id))).scalars()}
    needed = {str(page["floor_id"]) for page in stop["pages"] if page.get("floor_id")} | {stop["default_floor_id"]}
    if needed - floors:
        raise ResumeConflict("止めた後に、階が削除されています。図面の取り込みの画面から、読み取る頁を選び直してください")
    if await floor_member_counts(db, list(stop["floor_members"])) != stop["floor_members"]:
        # 置き換えの取込を続けると、止めた後に人が入れた部材が消える
        raise ResumeConflict("止めた後に、まだ読んでいない階の部材が変わっています。"
                             "図面の取り込みの画面から、置き換えるか足すかを選び直してください")
    return task, stop
