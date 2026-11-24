"""AI の費用の上限で止めた取込を、止めた頁から続ける（2026-11-25・作業指示書 W2-b）。

止めた取込の記録（background_tasks.result.cost_limit）に、続けるのに要る物だけを残す: 図面・頁・置き換えの扱い・
もう置き換え済みの階・まだの階の部材の印。続ける時は、止めた頁だけの新しい一括取込にする（済んだ頁は読み直さない）。
続きの費用は、同じ取込（run_id）の合計として数える。
"""
from __future__ import annotations

import hashlib
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import BackgroundTask, Drawing, Floor, Member, Project, TaskStatus
from src.services.ai_spend import LIMIT_NAMES, AISpendGuard

IMPORT_TASK_NAMES = ("ai-import-{}", "ai-import-batch-{}")


async def floor_member_marks(db: AsyncSession, floor_ids: list[str]) -> dict[str, str]:
    """階ごとの部材の印（数と id の指紋）。足した・外した・入れ替えたが分かる"""
    found: dict[str, list[str]] = {str(value): [] for value in floor_ids}
    if found:
        for floor_id, member_id in (await db.execute(select(Member.floor_id, Member.id).where(
                Member.floor_id.in_([UUID(value) for value in found]), Member.is_deleted.is_(False)))).all():
            found[str(floor_id)].append(str(member_id))
    return {floor: f"{len(ids)}:{hashlib.sha256(','.join(sorted(ids)).encode()).hexdigest()[:16]}"
            for floor, ids in found.items()}


async def stopped_import(db: AsyncSession, spend: AISpendGuard, *, drawing_id, mode: str, default_floor_id,
                         pages: list[dict], stops: list[dict] | None = None,
                         replaced_floors: set[str] | None = None) -> dict | None:
    """止めた取込の記録に足す欄。保管した図面からの取込だけ（都度の読み込みは、図面をもう一度選ぶ）"""
    stops = stops if stops is not None else [info for info in [spend.stop_info()] if info]
    if not stops or not pages or drawing_id is None:
        return None
    # いくつかの段で止まっていれば、一番外の段（1 日 > 取込 > 頁 > 要求）を画面に出す。増やすのは止まった段の全部
    order = list(LIMIT_NAMES)
    widest = max(stops, key=lambda info: order.index(info["limit"]))
    replaced = set(replaced_floors or ())
    waiting = [] if mode == "append" else sorted({
        str(page.get("floor_id") or default_floor_id) for page in pages if page.get("role") == "FLOOR_PLAN"} - replaced)
    return {**widest, "limits": [key for key in order if any(info["limit"] == key for info in stops)],
            "pages": pages, "drawing_id": str(drawing_id), "mode": mode, "default_floor_id": str(default_floor_id),
            "replaced_floors": sorted(replaced), "floor_members": await floor_member_marks(db, waiting),
            "multiplier": spend.multiplier, "run_id": spend.run_id}


class ResumeConflict(ValueError):
    """続けられない（理由は日本語）"""


def _left_nothing(result: dict | None) -> bool:
    """続きの取込が、部材も断面リストも 1 つも残さずに終わったと言い切れるか（言い切れない時は、続きを使ったとみなす）"""
    result = result or {}
    if result.get("error_code") == "E_TASK_DISPATCH":
        return True
    if result.get("status") == "cancelled":
        return result.get("data_may_be_partial") is False
    pages = result.get("pages")
    return (result.get("status") == "failed" and bool(pages) and not result.get("cost_limit")
            and all(page.get("status") in ("failed", "rejected") for page in pages))


async def find_stop(db: AsyncSession, project_id: UUID, organization_id: UUID | None) -> tuple[BackgroundTask, dict] | None:
    """今も続けられる「費用の上限で止めた取込」。続きの取込が何も残さずに終わっていれば、元の取込からやり直せる"""
    names = [name.format(project_id) for name in IMPORT_TASK_NAMES]
    recent = (await db.execute(select(BackgroundTask).where(
        BackgroundTask.name.in_(names),
        *([BackgroundTask.organization_id == organization_id] if organization_id else []))
        .order_by(BackgroundTask.created_at.desc(), BackgroundTask.id).limit(20)
        .execution_options(populate_existing=True))).scalars().all()
    children: dict[str, BackgroundTask] = {}
    for task in recent:
        stop = (task.result or {}).get("cost_limit")
        if stop:
            continued = stop.get("continued_task_id")
            if continued and not (continued in children and _left_nothing(children[continued].result)):
                return None
            return task, stop
        if task.status not in (TaskStatus.COMPLETED, TaskStatus.FAILED) or not _left_nothing(task.result):
            return None  # 止めた後に、別の取込が動いている・部材を残した
        children[str(task.id)] = task
    return None


async def resume_problem(db: AsyncSession, project_id: UUID, stop: dict) -> str | None:
    """続けられない理由（続けられるなら None）。積算準備の案内と、続きの要求の両方で同じ物を使う"""
    if (await db.execute(select(Drawing.id).where(Drawing.id == UUID(stop["drawing_id"]),
                                                  Drawing.project_id == project_id))).scalar_one_or_none() is None:
        return "止めた取込の図面が見つかりません。図面を保管し直してください"
    floors = {str(value) for value in (await db.execute(
        select(Floor.id).where(Floor.project_id == project_id))).scalars()}
    needed = {str(page["floor_id"]) for page in stop["pages"] if page.get("floor_id")} | {stop["default_floor_id"]}
    if needed - floors:
        return "止めた後に、階が削除されています。図面の取り込みの画面から、読み取る頁を選び直してください"
    if await floor_member_marks(db, list(stop["floor_members"])) != stop["floor_members"]:
        # 置き換えの取込を続けると、止めた後に人が入れた部材が消える
        return ("止めた後に、まだ読んでいない階の部材が変わっています。"
                "図面の取り込みの画面から、置き換えるか足すかを選び直してください")
    return None


async def resume_plan(db: AsyncSession, project_id: UUID, organization_id: UUID, task_id: UUID) -> tuple[BackgroundTask, dict]:
    """続きの取込の計画。案件の行を押さえ、同じ取込の二重の続行・取込中・止めた後に変わった階を断る"""
    await db.execute(select(Project.id).where(Project.id == project_id).with_for_update())
    names = [name.format(project_id) for name in IMPORT_TASK_NAMES]
    task = (await db.execute(select(BackgroundTask).where(
        BackgroundTask.id == task_id, BackgroundTask.organization_id == organization_id,
        BackgroundTask.name.in_(names)).with_for_update().execution_options(populate_existing=True))).scalar_one_or_none()
    if task is None or not (task.result or {}).get("cost_limit"):
        raise LookupError("費用の上限で止めた取込が見つかりません")
    found = await find_stop(db, project_id, organization_id)
    if found is None or found[0].id != task.id:
        raise ResumeConflict("この取込の続きはもう始めているか、止めた後に別の取込をしています。"
                             "図面の取り込みの画面から、読み取る頁を選び直してください")
    problem = await resume_problem(db, project_id, found[1])
    if problem:
        raise ResumeConflict(problem)
    return found
