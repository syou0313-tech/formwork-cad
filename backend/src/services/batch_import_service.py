"""複数ページ一括取込の中核ループ（WS-E・2026-07-31）

celery タスク（import_ai_batch_task）から呼ばれる。celery 殻から分離して
「符号表→伏図の順序・階ごとの mode 決定・失敗継続・計算1回」をユニットテスト可能にする。
"""
from __future__ import annotations

import logging
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)


class BatchImportService:

    @staticmethod
    async def run(
        db: AsyncSession,
        ai,                       # AIVisionService
        content: bytes,
        project_id: UUID,
        default_floor_id: UUID,
        drawing_id: UUID,
        mode: str,
        pages_plan: list[dict],
        reporter,                 # TaskProgressReporter / NullProgressReporter
    ) -> dict:
        """実行計画を処理し、background_tasks へ書くべき結果を返す。

        戻り値: {"task_status": "COMPLETED"|"FAILED", "result": {...}}
        """
        from src.db.models import FLOOR_SCOPE_COMMON
        from src.services.drawing_preprocess_service import DrawingPreprocessService
        from src.services.import_pipeline_service import ImportPipelineService
        from src.services.member_schedule_service import MemberScheduleService
        from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2

        schedule_pages = [p for p in pages_plan if p.get("role") == "SCHEDULE"]
        plan_pages = [p for p in pages_plan if p.get("role") == "FLOOR_PLAN"]
        total = len(schedule_pages) + len(plan_pages)
        page_results: list[dict] = []
        all_warnings: list[dict] = []
        done = 0

        # --- 1. 符号表頁を先に読む（符号表ファーストの構造的保証） ---
        for p in schedule_pages:
            page_no = int(p["page"])
            await reporter.report(
                "PAGE_IMPORT", 5 + int(done / max(total, 1) * 70),
                f"{page_no}頁目（符号表）を読み取っています",
                extra={"current_page": page_no, "total_pages": total,
                       "pages": page_results})
            entry: dict = {"page": page_no, "role": "SCHEDULE", "status": "running"}
            try:
                # 階別断面（段階2-3）: 頁計画で階を指定された符号表頁はその階の断面として
                # 保存する（実図面の柱リストは同一符号C1が階ごとに違う断面を持つ）。
                # 階の指定が無い頁は「共通」＝全階のフォールバックとして保存する
                sched_floor_id = p.get("floor_id")
                floor_scope = (
                    await MemberScheduleService.floor_scope_for_floor(
                        db, UUID(str(sched_floor_id)))
                    if sched_floor_id else None
                )
                image_bytes, image_mime, _ = DrawingPreprocessService.prepare_image(
                    content, page=page_no)
                res = await ai.extract_member_schedule(image_bytes, mime_type=image_mime)
                if not res.get("success"):
                    entry.update(status="failed", errors=[{
                        "code": res.get("error_code") or "E_AI_PARSE",
                        "message": res.get("error")}])
                else:
                    stats = await MemberScheduleService.save_extracted(
                        db, project_id, res.get("schedules", []), source_page=page_no,
                        floor_scope=floor_scope)
                    entry.update(status="done", saved=stats["saved"],
                                 floor_scope=floor_scope or FLOOR_SCOPE_COMMON)
            except Exception as e:
                logger.exception(f"符号表頁 {page_no} の処理に失敗")
                entry.update(status="failed",
                             errors=[{"code": "E_INTERNAL", "message": str(e)}])
            page_results.append(entry)
            done += 1

        # --- 2. 伏図頁を順に取り込む（階ごとに初回のみ指定 mode・以降 append） ---
        replaced_floors: set[str] = set()
        for p in plan_pages:
            page_no = int(p["page"])
            floor_id = str(p.get("floor_id") or default_floor_id)
            await reporter.report(
                "PAGE_IMPORT", 5 + int(done / max(total, 1) * 70),
                f"{page_no}頁目（伏図）を取り込んでいます",
                extra={"current_page": page_no, "total_pages": total,
                       "pages": page_results})
            entry = {"page": page_no, "role": "FLOOR_PLAN", "status": "running",
                     "floor_id": floor_id}
            page_mode = ("append" if (mode == "append" or floor_id in replaced_floors)
                         else "replace")
            try:
                result = await ImportPipelineService.run_import_pipeline(
                    db=db, project_id=project_id, image_data=content,
                    floor_id=UUID(floor_id), use_mock=False, page=page_no,
                    mode=page_mode, drawing_id=drawing_id,
                    run_calculation=False,
                )
                if result.get("status") == "REJECTED":
                    entry.update(status="rejected", errors=result.get("errors"))
                elif result.get("status") == "FAILED":
                    entry.update(status="failed", errors=[{
                        "code": result.get("error_code") or "E_INTERNAL",
                        "message": result.get("error")}])
                else:
                    if page_mode == "replace":
                        replaced_floors.add(floor_id)
                    entry.update(status="done",
                                 members_created=result.get("extracted_count", 0),
                                 schedule_matched=result.get("schedule_matched", 0))
                    for w in (result.get("warnings") or []):
                        all_warnings.append({**w, "page": page_no})
            except Exception as e:
                logger.exception(f"伏図頁 {page_no} の取込に失敗")
                await db.rollback()
                entry.update(status="failed",
                             errors=[{"code": "E_INTERNAL", "message": str(e)}])
            page_results.append(entry)
            done += 1

        # --- 3. 最後に1回だけ立体計算＋型枠面積（頁数×数分への悪化を構造的に防ぐ） ---
        imported_ok = [r for r in page_results
                       if r["role"] == "FLOOR_PLAN" and r["status"] == "done"]
        calc_result = None
        if imported_ok:
            await reporter.report(
                "CALC", 80, "立体計算を実行しています（最も時間がかかる工程です）",
                extra={"total_pages": total, "pages": page_results})
            calc_result = await SpatialCalculationServiceV2.run_full_pipeline(db, project_id)

        # --- 最終ステータス（沈黙させない: 部分失敗・警告は success と別の顔にする） ---
        ok_count = len([r for r in page_results if r["status"] == "done"])
        if ok_count == 0:
            task_status = "FAILED"
            result_status = "failed"
            message = "すべての頁の取り込みに失敗しました"
        elif ok_count < len(page_results) or all_warnings:
            task_status = "COMPLETED"
            result_status = "warning"
            ng = len(page_results) - ok_count
            parts = []
            if ng:
                parts.append(f"失敗{ng}頁")
            if all_warnings:
                parts.append(f"警告{len(all_warnings)}件")
            message = f"一括取込完了（{'・'.join(parts)}）"
        else:
            task_status = "COMPLETED"
            result_status = "success"
            message = f"一括取込完了（全{len(page_results)}頁）"

        return {
            "task_status": task_status,
            "result": {
                "progress": 100, "phase": "DONE",
                "status": result_status, "message": message,
                "pages": page_results, "total_pages": total,
                "warnings": all_warnings,
                "members_created": sum(r.get("members_created", 0) for r in page_results),
                "schedule_matched": sum(r.get("schedule_matched", 0) for r in page_results),
                "calculation": (calc_result or {}).get("status")
                if isinstance(calc_result, dict) else None,
                "warning": all_warnings[0]["message"] if all_warnings else None,
            },
        }
