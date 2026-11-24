"""図面の取込がどこまで進んだか（次の一手・続きから再開する図面の材料・2026-11-24）。

頁の判定だけ済んで取り込んでいない図面を 1 件だけ選ぶ。見るのは記録だけで、AI も新しい判定も使わない:
判定の結果（drawings.page_roles）・その図面から作った部材・案件の取込の処理の記録。
"""
from __future__ import annotations

from datetime import timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.error_codes import user_message
from src.db.models import BackgroundTask, Drawing, Floor, Member, TaskStatus
from src.services.import_resume import dispatched

# 動いたままの記録が残った時（処理担当が落ちた等）に、案内を止め続けない長さ。伏図 1 頁の読み取りは最長でも 10 分ほど
RUNNING_SILENCE_LIMIT = timedelta(minutes=15)


def role_counts(page_roles) -> dict[str, int]:
    roles = [page.get("role") for page in page_roles or [] if isinstance(page, dict)]
    return {"plan_pages": roles.count("FLOOR_PLAN"), "schedule_pages": roles.count("SCHEDULE"),
            "column_key_pages": roles.count("COLUMN_KEY")}


_PREFIXES = ("エラー: ", "取り込みを中止しました: ")


def failed_pages(result) -> list[dict]:
    """読めなかった頁（失敗・却下）。伏図が先"""
    pages = result.get("pages") if isinstance(result, dict) else None
    found = [page for page in pages or [] if isinstance(page, dict) and page.get("status") in ("failed", "rejected")]
    return sorted(found, key=lambda page: page.get("role") != "FLOOR_PLAN")


def failure_reason(result) -> str:
    """失敗した取込の記録 → 利用者に見せる理由（1 つ）。頁ごとの理由が先。内部の例外の文は見せない"""
    result = result if isinstance(result, dict) else {}
    if result.get("status") == "cancelled":
        return "読み取りを中止しました"
    errors = [error for source in (*failed_pages(result), result) for error in source.get("errors") or []
              if isinstance(error, dict) and error.get("message")]
    if errors:
        return user_message("E_INTERNAL") if errors[0].get("code") in (None, "E_INTERNAL") else errors[0]["message"]
    message = result.get("message")
    if isinstance(message, str) and result.get("error_code") not in (None, "E_INTERNAL"):
        # 記録の文は組み立て済み（コードの文は埋める値が要る物がある）
        for prefix in _PREFIXES:
            message = message.removeprefix(prefix)
        return message
    return user_message("E_INTERNAL")


async def _cost_stop(db: AsyncSession, project_id: UUID, names: list[str]) -> dict | None:
    """直近の取込が AI の費用の上限で止まったままなら、続ける時に要る事（止めた頁の数・段・額）"""
    row = (await db.execute(
        select(BackgroundTask.id, BackgroundTask.result).where(
            BackgroundTask.name.in_(names), dispatched())
        .order_by(BackgroundTask.created_at.desc(), BackgroundTask.id).limit(1))).first()
    stop = (row.result or {}).get("cost_limit") if row is not None else None
    if not stop:
        return None
    pages = stop.get("pages") or []
    continued = stop.get("continued_task_id")
    if continued and continued != str(row.id) and (await db.execute(select(BackgroundTask.id).where(
            BackgroundTask.id == UUID(continued), dispatched()))).scalar_one_or_none() is not None:
        return None
    return {"task_id": str(row.id), "pages": [page["page"] for page in pages],
            "schedule": any(page.get("role") == "SCHEDULE" for page in pages),
            "limit": stop["limit"], "limit_name": stop["limit_name"], "limit_usd": stop["limit_usd"],
            "used_usd": stop["used_usd"]}


async def import_start_state(db: AsyncSession, project_id: UUID) -> dict:
    """{"schedule_pages", "page_counts", "pending_import", "import_running", "last_failure", "cost_stop"}。

    取り込んだ図面とみなすのは、その図面から作った部材がある時か、図面を保管した後に済んだ取込がある時。
    どの図面の取込かは処理の記録に残っていないので、別の図面の取込が後から済んだ時は「途中」と言わない
    （出し過ぎより、出さない側に倒す。図面の一覧からはいつでも続けられる）。失敗した取込は数えない。
    """
    names = [f"ai-import-{project_id}", f"ai-import-batch-{project_id}"]
    drawings = (await db.execute(
        select(Drawing.id, Drawing.filename, Drawing.page_roles,
               select(func.max(func.coalesce(BackgroundTask.result["members_created"].as_integer(), 1))).where(
                   BackgroundTask.name.in_(names), BackgroundTask.status == TaskStatus.COMPLETED,
                   BackgroundTask.created_at >= Drawing.created_at).scalar_subquery().label("created_after"))
        .where(Drawing.project_id == project_id)
        .order_by(Drawing.created_at.desc(), Drawing.id))).all()
    with_members = set((await db.execute(
        select(Member.source_drawing_id).distinct().join(Floor, Member.floor_id == Floor.id)
        .where(Floor.project_id == project_id, Member.source_drawing_id.is_not(None)))).scalars())
    running = (await db.execute(
        select(func.count()).select_from(BackgroundTask).where(
            BackgroundTask.name.in_(names),
            BackgroundTask.status.in_([TaskStatus.PENDING, TaskStatus.RUNNING]),
            BackgroundTask.updated_at >= func.now() - RUNNING_SILENCE_LIMIT))).scalar_one()
    pending = None
    if not running:
        row = next((d for d in drawings
                    if d.page_roles and d.id not in with_members and not d.created_after
                    # 断面リストだけ読めて伏図が全部失敗した取込（部材 0）は、伏図がまだ途中
                    and (d.created_after is None or role_counts(d.page_roles)["plan_pages"])), None)
        if row is not None:
            pending = {"drawing_id": str(row.id), "filename": row.filename, **role_counts(row.page_roles)}
    # 直近の取込が失敗で終わった・読めなかった頁が残ったなら、その理由（その後に済んだ取込・動いている取込があれば None）
    last = None if running else (await db.execute(
        select(BackgroundTask.status, BackgroundTask.result, BackgroundTask.updated_at)
        .where(BackgroundTask.name.in_(names),
               BackgroundTask.status.in_([TaskStatus.COMPLETED, TaskStatus.FAILED]))
        .order_by(BackgroundTask.created_at.desc(), BackgroundTask.id).limit(1))).first()
    pages = failed_pages(last.result) if last is not None else []
    failure = ({"reason_ja": failure_reason(last.result),
                "at": last.updated_at.isoformat() if last.updated_at else None,
                "schedule_failed": any(page.get("role") == "SCHEDULE" for page in pages)}
               if last is not None and (last.status == TaskStatus.FAILED or pages) else None)
    cost_stop = None if running else await _cost_stop(db, project_id, names)
    counts = [role_counts(d.page_roles) for d in drawings]
    totals = {key: sum(c[key] for c in counts) for key in ("plan_pages", "schedule_pages", "column_key_pages")}
    totals["unclassified_drawings"] = sum(1 for d in drawings if not d.page_roles)
    return {"schedule_pages": totals["schedule_pages"], "page_counts": totals, "last_failure": failure,
            "cost_stop": cost_stop,
            "pending_import": pending, "import_running": bool(running)}
