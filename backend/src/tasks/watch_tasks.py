"""見張りの処理担当の仕事（計画の追記 9 の段 2・2026-11-12）。

read_drawing_words: 保管した図面の文字の層を読み、頁ごとの手がかり（階段・パラペット・設備基礎・EV・デッキ…）・図名・
階の高さの注記を、案件の設定 drawing_words に残す。AI を使わない（費用 0）。数量の列は書き換えない。
図面を保管した時と、見落としの疑いの画面の「図面の文字を読む」から頼まれる。
"""
import asyncio
import logging
from uuid import UUID

from src.celery_app import celery_app
from src.config import settings
from src.tasks.task_recovery import RecoverableTask

logger = logging.getLogger(__name__)


@celery_app.task(bind=True, name="read_drawing_words", base=RecoverableTask, autoretry_for=(), max_retries=0,
                 soft_time_limit=3500, time_limit=3600)
def read_drawing_words_task(self, project_id: str, task_db_id: str, drawing_ids: list[str] | None = None):
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
    from sqlalchemy.orm import sessionmaker

    from src.db.models import Drawing, Project
    from src.services.drawing_service import DrawingService
    from src.services.task_progress import TaskProgressReporter
    from src.services.watches.drawing_words import current_records, read_drawing, record_drawing
    from src.tasks.calculation_tasks import (
        claim_pending_background_task, complete_running_background_task, fail_active_background_task,
    )

    async_db_url = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")

    async def run() -> dict:
        engine = create_async_engine(async_db_url, pool_size=2, max_overflow=0)
        progress_engine = create_async_engine(async_db_url, pool_size=1, max_overflow=0)
        session_factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        reporter = TaskProgressReporter(sessionmaker(progress_engine, class_=AsyncSession, expire_on_commit=False),
                                        UUID(task_db_id))
        try:
            async with session_factory() as db:
                if not await claim_pending_background_task(db, task_db_id):
                    logger.warning("図面の文字を読む処理は受付中でなかったので無視しました: %s", task_db_id)
                    return {"ignored": True}
                try:
                    query = select(Drawing).where(Drawing.project_id == UUID(project_id)).order_by(Drawing.created_at)
                    if drawing_ids:
                        query = query.where(Drawing.id.in_([UUID(d) for d in drawing_ids]))
                    drawings = (await db.execute(query)).scalars().all()
                    # 壁の候補の帯の幅の窓に使う壁リストの厚さ（案件の符号表・2026-11-15・W1 の読み）と、取込の頁と図の
                    # 対応（取り込んだ部材から取り戻す・2026-11-15 直し 1）と、読む頁（直し 3）の材料。見張りと同じ入口
                    from src.services.watches.drawing_words import (
                        elevation_stale, section_views_stale, wall_materials, wall_stale,
                    )

                    frames_by_drawing, wall_schedule = await wall_materials(db, UUID(project_id))
                    if not drawing_ids:
                        # 全部を読む仕事は、今の記録が無い図面（未読・中身が変わった・読めなかった）と、壁の帯を読んだ時の
                        # 材料（取込の対応・壁リスト・読みの版）が今と違う図面を読む（図面を上げた直後に読んだ記録には取込の
                        # 部材が無い・2026-11-15 レビュー）と、軸組図の読みの版が今と違う図面（2026-11-20）と、頁の中の断面の図の題を読む前の図面（2026-11-23）
                        settings = (await db.execute(select(Project.settings).where(
                            Project.id == UUID(project_id)))).scalar_one_or_none()
                        rows = [{"id": str(d.id), "content_sha256": d.content_sha256} for d in drawings]
                        current, _unread, _failed = current_records(rows, settings)
                        drawings = [d for d in drawings if str(d.id) not in current
                                    or wall_stale(current[str(d.id)], frames_by_drawing.get(str(d.id)), wall_schedule)
                                    or elevation_stale(current[str(d.id)])
                                    or section_views_stale(current[str(d.id)], d.page_roles)]
                    done, failed, pages, handed = 0, 0, 0, 0
                    for index, drawing in enumerate(drawings, 1):
                        await reporter.report("WORDS", int(index / max(len(drawings), 1) * 95),
                                              f"{index}/{len(drawings)} 件目の図面の文字を読んでいます")
                        try:
                            content, page_count = await DrawingService.validated_content(db, drawing)
                            record = await asyncio.to_thread(
                                read_drawing, content, page_count, wall_schedule,
                                frames_by_drawing.get(str(drawing.id)) or {}, drawing.page_roles)
                            read_pages = page_count
                        except (OSError, ValueError) as exc:
                            # 実体が無い・壊れた図面は「読めなかった」として残す（黙って捨てない）
                            record = {"error": str(exc)[:200], "pages": {}, "unreadable": []}
                            read_pages = None
                        # 保存の直前に、図面の今の指紋とこの図面の最新の依頼を照らす（後から来た依頼・差し替わった図面には
                        # 残さない。古い仕事の遅い成功・失敗で新しい記録を上書きしない・2026-11-18 残作業 03 §4 の 3）
                        saved = await record_drawing(db, UUID(project_id), drawing.id, drawing.content_sha256, record,
                                                     task_id=task_db_id)
                        await db.commit()
                        if not saved:
                            handed += 1
                        elif read_pages is None:
                            failed += 1
                        else:
                            done += 1
                            pages += read_pages
                    message = (f"図面の文字を読みました（{done} 件・{pages} 頁）"
                               + (f"。読めなかった図面 {failed} 件" if failed else "")
                               + (f"。残さなかった図面 {handed} 件（後から頼まれた・消えた・差し替わった）" if handed else ""))
                    await complete_running_background_task(db, task_db_id, {
                        "progress": 100, "phase": "DONE", "status": "warning" if failed else "success",
                        "message": message, "drawings": done, "failed": failed, "pages": pages, "handed": handed})
                    return {"drawings": done, "failed": failed, "handed": handed}
                except Exception as exc:  # noqa: BLE001 — 失敗を行に残してから投げ直す
                    await db.rollback()
                    await fail_active_background_task(db, task_db_id, f"図面の文字を読めませんでした（{type(exc).__name__}）")
                    raise
        finally:
            await engine.dispose()
            await progress_engine.dispose()

    return asyncio.run(run())
