"""開発用の読み取りと再計算をそれぞれ1件の仕事として保存する。"""

import asyncio
import logging
from pathlib import Path
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.celery_app import celery_app
from src.config import settings
from src.db.models import BackgroundTask, Drawing, Floor, Project, TaskStatus
from src.services.drawing_service import DrawingService
from src.services.harness_v2 import ui_pilot
from src.tasks.calculation_tasks import (
    claim_pending_background_task,
    complete_running_background_task,
    fail_active_background_task,
)
from src.tasks.task_recovery import RecoverableTask

logger = logging.getLogger(__name__)
TASK_TIMEOUT = 60


@celery_app.task(name="reading_v2_pilot", base=RecoverableTask, time_limit=TASK_TIMEOUT, ignore_result=True)
def run_pilot_task(task_db_id: str, project_id: str, *, drawing_id: str | None = None,
                   floor_id: str | None = None, read_id: str | None = None):
    project_uuid = UUID(project_id)
    task_uuid = UUID(task_db_id)

    async def run():
        engine = create_async_engine(settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://"))
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as db:
                if not await claim_pending_background_task(db, task_uuid):
                    return
                try:
                    job = await db.get(BackgroundTask, task_uuid)
                    project = await db.get(Project, project_uuid)
                    read_name = f"{ui_pilot.READ_TASK_PREFIX}{project_id}"
                    expected_name = (ui_pilot.calculation_job_name(UUID(read_id), job.result["revision"])
                                     if read_id else read_name)
                    if (not ui_pilot.enabled(project_uuid) or project is None
                            or job.organization_id != project.organization_id or job.name != expected_name):
                        raise ValueError("この案件では開発用の読み取りを使えません")
                    if read_id:
                        reading = (await db.scalars(select(BackgroundTask).where(
                            BackgroundTask.id == UUID(read_id), BackgroundTask.name == read_name,
                            BackgroundTask.organization_id == project.organization_id,
                            BackgroundTask.status == TaskStatus.COMPLETED,
                        ))).one_or_none()
                        pilot = reading.result["pilot"] if reading else None
                        revision = job.result["revision"]
                        if not pilot or pilot["revision"] != revision:
                            raise ValueError("確認内容が更新されました。もう一度計算してください")
                        result = {"revision": revision, "quantity": ui_pilot.calculate(pilot)}
                        message = "開発用の柱の計算結果を保存しました"
                    else:
                        drawing = await DrawingService.get_for_project(db, UUID(drawing_id), project_uuid)
                        floor = (await db.scalars(select(Floor).where(
                            Floor.id == UUID(floor_id), Floor.project_id == project_uuid,
                        ))).one_or_none()
                        if drawing is None or floor is None or drawing.size_bytes > ui_pilot.MAX_PDF_BYTES:
                            raise ValueError("この案件に保管した開発用の1頁PDFと階を選んでください")
                        content, _ = await DrawingService.validated_content(db, drawing)
                        pilot = await asyncio.to_thread(ui_pilot.read_column, drawing.filename, content,
                                                        Path(settings.READING_V2_PILOT_REPLY), floor.name)
                        pilot.update({"drawing_id": drawing_id, "floor_id": floor_id})
                        result = {"pilot": pilot}
                        message = "候補を保存しました。「確認事項」で柱を確かめてください"
                    await complete_running_background_task(db, task_uuid, {
                        **result, "reading_v2_pilot": True, "phase": "DONE", "progress": 100, "message": message,
                    })
                except ValueError as exc:
                    await db.rollback()
                    await fail_active_background_task(db, task_uuid, str(exc))
                except Exception:
                    await db.rollback()
                    logger.exception("開発用の読み取り・計算に失敗しました（%s）", task_uuid)
                    await fail_active_background_task(db, task_uuid, "開発用の処理に失敗しました。もう一度お試しください")
        finally:
            await engine.dispose()

    asyncio.run(run())
