"""図面の取込がどこまで進んだか（次の一手・続きから再開する図面の材料・2026-11-24）。

頁の判定だけ済んで取り込んでいない図面を 1 件だけ選ぶ。見るのは記録だけで、AI も新しい判定も使わない:
判定の結果（drawings.page_roles）・その図面から作った部材・案件の取込の処理の記録。
"""
from __future__ import annotations

from datetime import timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import BackgroundTask, Drawing, Floor, Member, TaskStatus

# 動いたままの記録が残った時（処理担当が落ちた等）に、案内を止め続けない長さ。伏図 1 頁の読み取りは最長でも 10 分ほど
RUNNING_SILENCE_LIMIT = timedelta(minutes=15)


def role_counts(page_roles) -> dict[str, int]:
    roles = [page.get("role") for page in page_roles or [] if isinstance(page, dict)]
    return {"plan_pages": roles.count("FLOOR_PLAN"), "schedule_pages": roles.count("SCHEDULE"),
            "column_key_pages": roles.count("COLUMN_KEY")}


async def import_start_state(db: AsyncSession, project_id: UUID) -> dict:
    """{"schedule_pages", "pending_import", "import_running"}。

    取り込んだ図面とみなすのは、その図面から作った部材がある時か、図面を保管した後に済んだ取込がある時。
    どの図面の取込かは処理の記録に残っていないので、別の図面の取込が後から済んだ時は「途中」と言わない
    （出し過ぎより、出さない側に倒す。図面の一覧からはいつでも続けられる）。失敗した取込は数えない。
    """
    names = [f"ai-import-{project_id}", f"ai-import-batch-{project_id}"]
    drawings = (await db.execute(
        select(Drawing.id, Drawing.filename, Drawing.page_roles,
               select(BackgroundTask.id).where(
                   BackgroundTask.name.in_(names), BackgroundTask.status == TaskStatus.COMPLETED,
                   BackgroundTask.created_at >= Drawing.created_at).exists().label("imported_after"))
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
                    if d.page_roles and d.id not in with_members and not d.imported_after), None)
        if row is not None:
            pending = {"drawing_id": str(row.id), "filename": row.filename, **role_counts(row.page_roles)}
    return {"schedule_pages": sum(role_counts(d.page_roles)["schedule_pages"] for d in drawings),
            "pending_import": pending, "import_running": bool(running)}
