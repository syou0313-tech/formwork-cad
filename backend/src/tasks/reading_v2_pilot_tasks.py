"""開発用の読み取りと再計算をそれぞれ1件の仕事として保存する。"""

import asyncio
import logging
from pathlib import Path
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from celery.exceptions import SoftTimeLimitExceeded

from src.celery_app import celery_app
from src.config import settings
from src.db.models import BackgroundTask, Drawing, Floor, Project, TaskStatus
from src.services.drawing_service import DrawingService
from src.services.harness_v2 import rerun, saved_run, ui_pilot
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


async def _saved_drawing(db, task, project_id, *, publish=False):
    from src.api.deps import _reject_if_approved

    if not ui_pilot.saved_enabled(project_id) or task.name != f"{saved_run.PREFIX}{project_id}":
        raise saved_run.Rejected(saved_run.INVALID)
    query = select(Project).where(Project.id == project_id, Project.organization_id == task.organization_id)
    if publish:
        query = query.with_for_update().execution_options(populate_existing=True)
    project = await db.scalar(query)
    if not project:
        raise saved_run.Rejected(saved_run.INVALID)
    _reject_if_approved(project)
    pilot = task.result["pilot"]
    query = select(Drawing).where(Drawing.id == UUID(pilot["drawing_id"]), Drawing.project_id == project_id)
    if publish:
        query = query.with_for_update().execution_options(populate_existing=True)
    drawing = await db.scalar(query)
    if not drawing:
        raise saved_run.Rejected(saved_run.WRONG_FILE)
    saved_run.verify_pdf(drawing, pilot["sha256"])
    return drawing


@celery_app.task(name="reading_v2_saved", base=RecoverableTask, soft_time_limit=3300,
                 time_limit=3600, ignore_result=True)
def run_saved_task(task_db_id: str, project_id: str):
    task_id, project = UUID(task_db_id), UUID(project_id)

    async def run():
        engine = create_async_engine(settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://"))
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as db:
                if not await claim_pending_background_task(db, task_id):
                    return
                try:
                    job = await db.get(BackgroundTask, task_id)
                    drawing = await _saved_drawing(db, job, project)
                    await db.commit()  # 大きな記録の照合中は接続や行ロックを保持しない。

                    async def progress(step):
                        active = await db.scalar(update(BackgroundTask).where(
                            BackgroundTask.id == task_id,
                            BackgroundTask.organization_id == job.organization_id,
                            BackgroundTask.status == TaskStatus.RUNNING,
                        ).values(result={**job.result, "step": step}).returning(BackgroundTask.id))
                        await db.commit()
                        if not active:
                            raise saved_run.Rejected("処理を中止しました")

                    attached = await saved_run.connect(drawing, job.result["pilot"]["sha256"], task_id,
                                                       progress=progress)
                    current = await _saved_drawing(db, job, project, publish=True)
                    attached["pilot"]["filename"] = current.filename
                    await complete_running_background_task(db, task_id, {
                        **attached, "requested_by": job.result["requested_by"],
                        "message": "保存結果を社内確認用に接続しました", "phase": "DONE", "progress": 100,
                    })
                except Exception as exc:
                    await db.rollback()
                    logger.exception("読取の保存結果を照合できませんでした（%s）", task_id)
                    message = str(exc) if isinstance(exc, saved_run.Rejected) else saved_run.INVALID
                    await fail_active_background_task(db, task_id, message)
        finally:
            await engine.dispose()

    asyncio.run(run())


# 全体の task_soft_time_limit（300 秒）は約 25 分の流し直しより短いので、任務ごとに上限を付ける。
RERUN_SOFT_LIMIT = rerun.TASK_LIMIT_SECONDS - 300


@celery_app.task(name="reading_v2_rerun", soft_time_limit=RERUN_SOFT_LIMIT, time_limit=rerun.TASK_LIMIT_SECONDS,
                 ignore_result=True)
def run_rerun_task(task_db_id: str, project_id: str, run: str | None = None):
    """保存済みの答えで流し直し、成功したら表示用のまとめと版を差し替える。失敗時は前のまとめを保つ。

    run は受け付けた時に振った回の番号。自分の回でなければ（後から別の回が受け付けられた・古い印のまま
    キューから出てきた）流さず、書き戻しもしない。回の無い以前の依頼は run=None。
    流し直しの本体は任務の主の糸で流す（時間切れの知らせが段の子プロセスの待ちに届き、子をグループごと止める）。
    時間切れの時は、自分の回なら「失敗」と理由を書き戻す。
    """
    project_uuid, task_uuid = UUID(project_id), UUID(task_db_id)

    def database(work):
        async def wrapped():
            engine = create_async_engine(settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://"))
            try:
                async with async_sessionmaker(engine, expire_on_commit=False)() as db:
                    return await work(db)
            finally:
                await engine.dispose()
        return asyncio.run(wrapped())

    async def locked(db):
        return (await db.scalars(select(BackgroundTask).where(BackgroundTask.id == task_uuid)
                                 .with_for_update().execution_options(populate_existing=True))).one_or_none()

    async def begin(db):
        """自分の回か確かめて処理を始めた時刻を書き、流すのに要る物を返す。None なら流さない。"""
        task = await locked(db)
        started = rerun.mark_started(dict(task.result or {}), run) if task is not None else None
        if started is None:
            await db.rollback()
            logger.warning("流し直しの回が変わっていたので流しません（%s・回 %s）", task_uuid, run)
            return None
        task.result = started
        await db.commit()
        try:
            if saved_run.KEY in task.result:
                drawing = await _saved_drawing(db, task, project_uuid)
                return {"result": task.result, "content": DrawingService.read_bytes(drawing)}
            project = await db.get(Project, project_uuid)
            if (project is None or not ui_pilot.enabled(project_uuid)
                    or task.organization_id != project.organization_id):
                raise ValueError("この案件では流し直しを使えません")
            result = dict(task.result)
            pilot = result["pilot"]
            drawing = await DrawingService.get_for_project(db, UUID(pilot["drawing_id"]), project_uuid)
            if drawing is None:
                raise ValueError("根拠の原図を確認できません")
            content, _ = await DrawingService.validated_content(db, drawing)
            return {"result": result, "content": content, "pilot": pilot}
        except ValueError as exc:
            return {"outcome": _failed(str(exc))}
        except Exception:
            logger.exception("流し直しの準備に失敗しました（%s）", task_uuid)
            return {"outcome": _failed("流し直しの処理に失敗しました")}

    def finish(outcome):
        async def write(db):
            # 長い処理の後に、行を鍵つきで読み直し、自分の回の時だけ流し直しの欄とまとめを書き戻す。
            published = outcome
            if saved_run.KEY in outcome:
                # 案件→読取の順番で鍵を取り、長い処理中の承認や原図変更も反映する。
                try:
                    task = await db.get(BackgroundTask, task_uuid)
                    await _saved_drawing(db, task, project_uuid, publish=True)
                except Exception:
                    await db.rollback()
                    published = _failed(saved_run.INVALID)
            latest = await locked(db)
            if latest is None or not rerun.owns(latest.result, run):
                await db.rollback()
                logger.warning("流し直しの回が変わっていたので結果を書き戻しません（%s・回 %s）", task_uuid, run)
                return
            if saved_run.KEY in latest.result and published["状態"] == rerun.DONE:
                if (saved_run.KEY not in published or
                        published["view_summary"]["版"] != latest.result["view_summary"]["版"] + 1):
                    published = _failed(saved_run.INVALID)
            updated = rerun.apply_outcome(dict(latest.result), published)
            if published["状態"] == rerun.DONE and saved_run.KEY in published:
                updated.update({key: published[key] for key in (saved_run.KEY, rerun.SOURCE_KEY)})
            latest.result = updated
            await db.commit()
        database(write)

    try:
        prepared = database(begin)
        if prepared is None:
            return
        outcome = prepared.get("outcome")
        if outcome is None:
            result = prepared["result"]
            try:
                if saved_run.KEY in result:
                    outcome = saved_run.execute(result, task_uuid, prepared["content"])
                else:
                    outcome = rerun.execute(result["view_summary"], rerun.answers_from_entries(result.get("view_answers")),
                                            result.get(rerun.SOURCE_KEY) or {}, prepared["content"],
                                            prepared["pilot"]["sha256"])
            except SoftTimeLimitExceeded:
                raise
            except Exception:
                logger.exception("流し直しに失敗しました（%s）", task_uuid)
                outcome = _failed("流し直しの処理に失敗しました")
    except SoftTimeLimitExceeded:
        logger.warning("流し直しが時間切れになりました（%s・回 %s）", task_uuid, run)
        outcome = _failed(rerun.TIMED_OUT.format(minutes=RERUN_SOFT_LIMIT // 60))
    finish(outcome)


def _failed(reason):
    return {"状態": rerun.FAILED, "理由": reason, "直せなかった答え": [], "view_summary": None}
