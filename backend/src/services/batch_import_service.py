"""複数ページ一括取込の中核ループ（WS-E・2026-07-31）

celery タスク（import_ai_batch_task）から呼ばれる。celery 殻から分離して
「符号表→伏図の順序・階ごとの mode 決定・失敗継続・計算1回」をユニットテスト可能にする。
"""
from __future__ import annotations

import asyncio
import logging
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

_FINAL_CALC_WARNING = (
    "取り込んだ頁の部材は保存済みです。同じ図面を再取込しないでください。"
    "再計算を実行するか、必要なら取込前スナップショットから復元してください"
)


class BatchImportService:

    @staticmethod
    async def read_column_key_page(
        db: AsyncSession, project_id: UUID, content: bytes, page_no: int, drawing_id: UUID | None,
        merge: bool = False,
    ) -> dict:
        """柱の符号の図 1 頁を読み、案件の設定 column_marks に保存する。戻り値は頁ごとの結果の欄

        merge: 同じ一括取込の 2 枚目以降（柱の符号の図が階ごと・左右に分かれている図面）。前の頁の結果に足す。
               同じ交点に違う符号がある時は、その交点を外して件数に出す（どちらが正しいか決められない）。
               1 枚目は置き換える（前に読んだ別の図面の符号を残さない）。
        """
        import asyncio

        from sqlalchemy import select
        from sqlalchemy.orm.attributes import flag_modified

        from src.core.error_codes import user_message
        from src.db.models import MemberSchedule, Project
        from src.services.drawing_text_reading import read_column_key
        from src.services.import_pipeline_service import ImportPipelineService
        from src.services.label_anchored_extraction_service import schedule_types_by_symbol
        from src.services.member_schedule_service import normalize_symbol

        words = await asyncio.to_thread(ImportPipelineService._extract_pdf_text_evidence, content, page_no, True)
        rows = (await db.execute(
            select(MemberSchedule).where(MemberSchedule.project_id == project_id))).scalars().all()
        key = read_column_key(words, schedule_types_by_symbol(rows))
        if key is None:
            return {"status": "failed", "errors": [{
                "code": "E_COLUMN_KEY_UNREADABLE", "message": user_message("E_COLUMN_KEY_UNREADABLE")}]}
        # 行を押さえてから読む（設定の同時の変更を上書きしない）。この接続で読み込み済みの値は使わず、DB の今の値で判定する
        project = (await db.execute(
            select(Project).where(Project.id == project_id).with_for_update()
            .execution_options(populate_existing=True))).scalar_one()
        if (project.settings or {}).get("status") == "approved":
            # 取込の途中で承認（確定）された案件は変えない（伏図の頁と同じ扱い。文は共通のものを使う）
            await db.rollback()
            await ImportPipelineService._assert_not_approved(db, project_id)
        marks, pages = dict(key["marks"]), [page_no]
        grid_x, grid_y = list(key["grid_x"]), list(key["grid_y"])
        previous = (project.settings or {}).get("column_marks") if merge else None
        if isinstance(previous, dict) and isinstance(previous.get("marks"), dict):
            marks = dict(previous["marks"])
            for at, symbol in key["marks"].items():
                if at in marks and normalize_symbol(marks[at]) != normalize_symbol(symbol):
                    key["conflicts"].append({"at": at, "symbols": sorted({marks[at], symbol})})
                    marks.pop(at)
                elif not any(conflict["at"] == at for conflict in key["conflicts"]):
                    marks[at] = symbol
            pages = [*(previous.get("pages") or [previous.get("page")]), page_no]
            grid_x = [*previous.get("grid_x", []), *(label for label in grid_x if label not in previous.get("grid_x", []))]
            grid_y = [*previous.get("grid_y", []), *(label for label in grid_y if label not in previous.get("grid_y", []))]
        project.settings = {**(project.settings or {}), "column_marks": {
            "version": 1, "drawing_id": str(drawing_id) if drawing_id else None, "page": pages[0], "pages": pages,
            "marks": marks, "grid_x": grid_x, "grid_y": grid_y}}
        flag_modified(project, "settings")
        await db.commit()
        result = {"status": "done", "columns": len(key["marks"]), "columns_total": len(marks),
                  "unassigned": key["unassigned"][:20], "conflicts": key["conflicts"][:20]}
        if key["unassigned"] or key["conflicts"]:
            names = "・".join(key["unassigned"][:10] + [c["at"] for c in key["conflicts"][:10]])
            result["warnings"] = [{
                "code": "W_COLUMN_KEY_PARTIAL", "severity": "review",
                "message": user_message("W_COLUMN_KEY_PARTIAL",
                                        count=len(key["unassigned"]) + len(key["conflicts"]), names=names),
                "detail": {"page": page_no}}]
        return result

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
        validated_page_count: int | None = None,
        spend=None,               # AISpendGuard（費用の上限の番）。全頁で 1 つ
        already_replaced_floors: set[str] | None = None,  # 続きの取込: 前の取込で置き換え済みの階（足していく）
    ) -> dict:
        """実行計画を処理し、background_tasks へ書くべき結果を返す。

        戻り値: {"task_status": "COMPLETED"|"FAILED", "result": {...}}
        """
        from src.db.models import FLOOR_SCOPE_COMMON
        from src.services.drawing_preprocess_service import DrawingPreprocessService
        from src.services.import_pipeline_service import ImportPipelineService
        from src.services.member_schedule_service import MemberScheduleService
        from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2
        from src.services.ai_spend import ERROR_CODE as COST_LIMIT
        from src.services.task_progress import TaskInactiveError

        cost_stops: list[dict] = []
        cost_pages: list[dict] = []

        schedule_stop: dict | None = None

        def mark_cost_stop(entry: dict, plan_entry: dict, info: dict | None = None) -> None:
            """費用の上限で止めた頁の印（失敗と同じ扱いのまま、続きから読める頁として残す）"""
            info = info or (spend.stop_info() if spend is not None else None)
            if info is None or all(error.get("code") != COST_LIMIT for error in entry.get("errors") or []):
                return
            entry["stop_reason"] = "cost_limit"
            cost_stops.append(info)
            cost_pages.append({"page": entry["page"], "role": entry["role"],
                               "floor_id": str(plan_entry["floor_id"]) if plan_entry.get("floor_id") else None,
                               **{key: plan_entry[key] for key in ("jww_regions", "jww_sha256")
                                  if plan_entry.get(key)}})

        schedule_pages = [p for p in pages_plan if p.get("role") == "SCHEDULE"]
        column_key_pages = [p for p in pages_plan if p.get("role") == "COLUMN_KEY"]
        # 断面リストの「階」を、この案件の階の名前から選ばせる（図面の「2階」「R階」を階の名前へ寄せる）
        floor_names: list[str] = []
        if schedule_pages:
            floor_names = await MemberScheduleService.project_floor_names(db, project_id)
        plan_pages = [p for p in pages_plan if p.get("role") == "FLOOR_PLAN"]
        # 断面図・詳細図の頁（W5 の (6) の 2・2026-11-28）: 伏図の後に、図ごとに読む。部材と数量の列は変えない
        from src.services.reading.sections import FIGURE_PAGE_ROLES
        figure_pages = [p for p in pages_plan if p.get("role") in FIGURE_PAGE_ROLES]
        total = len(schedule_pages) + len(column_key_pages) + len(plan_pages) + len(figure_pages)
        page_results: list[dict] = []
        all_warnings: list[dict] = []
        done = 0

        # --- 0. 工区の図を先に読む（板 T-K0 の (2)・決定 24: 範囲を最初に決める）。案件に工区わけ・施工範囲の資料が
        # あり、まだ読んでいない時だけ AI を呼び、人の答えの無い工区の決めごとの行を書く（最初の 1 問が出る）。
        # 拾う工区は「両方」のまま書く（人が選ぶまで数量は変わらない）。失敗しても取込は続ける（理由は警告に残す）
        work_zone_reading = None
        try:
            from src.services.reading.work_zone_figure import read_for_import as read_work_zones
            await reporter.ensure_active()
            if any(p.get("jww_regions") for p in pages_plan):
                # 工区の自動検索は選択外も含む原図を送るため、範囲指定時は起動しない。
                all_warnings.append({
                    "code": "W_JWW_WORK_ZONE_SKIPPED", "severity": "review",
                    "message": "範囲を指定したため工区図の自動読取を省きました。拾う工区を確認してください。",
                    "detail": {},
                })
            else:
                work_zone_reading = await read_work_zones(db, project_id, ai, spend=spend, progress=reporter)
        except TaskInactiveError:
            await db.rollback()
            raise
        except Exception as e:  # noqa: BLE001 — 工区の図が読めなくても部材の取込は止めない
            logger.exception("工区の図の読みに失敗")
            await db.rollback()
            all_warnings.append({"code": "W_WORK_ZONE_UNREAD", "severity": "review",
                                 "message": f"工区の図を読めませんでした（{type(e).__name__}）。拾う工区の画面で"
                                            "境を入れてください", "detail": {}})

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
                prepare_kwargs = {"page": page_no}
                if p.get("jww_regions"):
                    prepare_kwargs["jww_regions"] = p["jww_regions"]
                if validated_page_count is not None:
                    prepare_kwargs["validated_page_count"] = validated_page_count
                image_bytes, image_mime, schedule_meta = await asyncio.to_thread(
                    DrawingPreprocessService.prepare_image, content, **prepare_kwargs,
                )
                # JWW を補って読んだ断面リストも、人へ届ける（2026-12-12 点検）
                from src.services.import_pipeline_service import _jww_read_adjusted_warning
                from src.services.jww_selection import region_warning
                for note in (_jww_read_adjusted_warning(schedule_meta), region_warning(schedule_meta)):
                    if note:
                        warning = {**note, "detail": {**note["detail"], "page": page_no}}
                        entry.setdefault("warnings", []).append(warning)
                        all_warnings.append(warning)
                if spend is not None:
                    spend.start_page(page_no)
                res = await ai.extract_member_schedule(
                    image_bytes, mime_type=image_mime, floor_names=floor_names or None)
                if not res.get("success"):
                    entry.update(status="failed", errors=[{
                        "code": res.get("error_code") or "E_AI_PARSE",
                        "message": res.get("error")}])
                    mark_cost_stop(entry, p)
                    if entry.get("stop_reason") and schedule_stop is None:
                        schedule_stop = {"errors": entry["errors"], "info": spend.stop_info()}
                else:
                    await reporter.ensure_active()
                    stats = await MemberScheduleService.save_extracted(
                        db, project_id, res.get("schedules", []), source_page=page_no,
                        floor_scope=floor_scope)
                    entry.update(status="done", saved=stats["saved"],
                                 floor_scope=floor_scope or FLOOR_SCOPE_COMMON,
                                 floors=stats.get("floors") or [], steel=stats.get("steel", 0))
                    collisions = stats.get("case_collisions") or []
                    if collisions:
                        from src.core.error_codes import user_message
                        names = "・".join(f"{c['kept']}/{c['skipped']}" for c in collisions[:10])
                        warning = {"code": "W_SCHEDULE_CASE_COLLISION", "severity": "review",
                                   "message": user_message("W_SCHEDULE_CASE_COLLISION", names=names),
                                   "detail": {"page": page_no, "symbols": collisions[:50]}}
                        entry.setdefault("warnings", []).append(warning)
                        all_warnings.append(warning)
            except TaskInactiveError:
                await db.rollback()
                raise
            except Exception as e:
                logger.exception(f"符号表頁 {page_no} の処理に失敗")
                # 失敗した頁の途中まで足した行を捨てる（2026-11-15・処理担当の洗い出し 3 の b2）。捨てないと、
                # 次の頁の確定で「失敗」と表示した頁の行の一部が保存され、部材の断面に使われる
                await db.rollback()
                entry.update(status="failed",
                             errors=[{"code": "E_INTERNAL", "message": str(e)}])
            page_results.append(entry)
            done += 1

        # --- 1b. 柱の符号の図（柱芯線図）: 図面の文字から、通り芯の交点ごとの柱の符号を取り出す ---
        # 伏図には柱の符号が書かれていない。断面リストの後・伏図の前に読み、伏図の柱の名前に使う。AI は使わない
        for key_index, p in enumerate(column_key_pages):
            page_no = int(p["page"])
            await reporter.report(
                "PAGE_IMPORT", 5 + int(done / max(total, 1) * 70),
                f"{page_no}頁目（柱の符号の図）から柱の符号を取り出しています",
                extra={"current_page": page_no, "total_pages": total, "pages": page_results})
            entry = {"page": page_no, "role": "COLUMN_KEY", "status": "running"}
            try:
                await reporter.ensure_active()
                entry.update(await BatchImportService.read_column_key_page(
                    db, project_id, content, page_no, drawing_id, merge=key_index > 0))
                all_warnings.extend(entry.get("warnings") or [])
            except TaskInactiveError:
                await db.rollback()
                raise
            except Exception as e:
                logger.exception(f"柱の符号の図 {page_no} 頁の処理に失敗")
                await db.rollback()
                entry.update(status="failed", errors=[{"code": "E_INTERNAL", "message": str(e)}])
            page_results.append(entry)
            done += 1

        # 伏図の初回退避・費用上限からの再開用に階ごとの mode を保つ。
        # どちらの mode でも同一出所の再読ならその頁・範囲の未確定分だけを入れ替える。
        replaced_floors: set[str] = set(already_replaced_floors or ())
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
            if schedule_stop is not None:
                # 断面リストを費用の上限で止めた時は、伏図も読まずに残す（寸法の無いまま入れると、続きで断面リストを
                # 読んでも入った部材の断面は埋まらない）。続きは断面リストから
                entry.update(status="failed", errors=schedule_stop["errors"])
                mark_cost_stop(entry, p, schedule_stop["info"])
                page_results.append(entry)
                done += 1
                continue
            page_mode = ("append" if (mode == "append" or floor_id in replaced_floors)
                         else "replace")
            try:
                pipeline_kwargs = {
                    "db": db,
                    "project_id": project_id,
                    "image_data": content,
                    "floor_id": UUID(floor_id),
                    "use_mock": False,
                    "page": page_no,
                    "mode": page_mode,
                    "drawing_id": drawing_id,
                    "progress": reporter,
                    "run_calculation": False,
                }
                if p.get("jww_regions"):
                    pipeline_kwargs["jww_regions"] = p["jww_regions"]
                if validated_page_count is not None:
                    pipeline_kwargs["validated_page_count"] = validated_page_count
                if spend is not None:
                    pipeline_kwargs["spend"] = spend
                result = await ImportPipelineService.run_import_pipeline(**pipeline_kwargs)
                pipeline_status = str(result.get("status") or "").upper()
                if pipeline_status == "REJECTED":
                    entry.update(
                        status="rejected",
                        errors=result.get("errors"),
                        step=result.get("step"),
                        tiled_import=result.get("tiled_import"),
                        tile_findings=result.get("tile_findings") or [],
                    )
                elif pipeline_status == "FAILED":
                    entry.update(
                        status="failed",
                        errors=[{
                            "code": result.get("error_code") or "E_INTERNAL",
                            "message": result.get("error"),
                        }],
                        step=result.get("step"),
                        tiled_import=result.get("tiled_import"),
                        tile_findings=result.get("tile_findings") or [],
                    )
                    mark_cost_stop(entry, p)
                else:
                    if page_mode == "replace":
                        replaced_floors.add(floor_id)
                    entry.update(status="done",
                                 members_created=result.get(
                                     "members_created",
                                     result.get("extracted_count", 0),
                                 ),
                                 schedule_matched=result.get("schedule_matched", 0))
                    entry["tiled_import"] = result.get("tiled_import")
                    entry["tile_findings"] = result.get("tile_findings") or []
                    if pipeline_status == "PARTIAL":
                        entry["partial"] = True
                    for w in (result.get("warnings") or []):
                        all_warnings.append({**w, "page": page_no})
            except TaskInactiveError:
                await db.rollback()
                raise
            except Exception as e:
                logger.exception(f"伏図頁 {page_no} の取込に失敗")
                await db.rollback()
                entry.update(status="failed",
                             errors=[{"code": "E_INTERNAL", "message": str(e)}])
            page_results.append(entry)
            done += 1

        # --- 2b. 断面図・詳細図の頁を図ごとに読む（読取のハーネス 段 2・W5 の (6) の 2・2026-11-28） ---
        # 伏図の後に読む（費用の上限で止まる時に、部材を作る頁を先に済ませる）。読んだ候補と質問は案件の設定
        # section_readings に残す（部材・数量は変えない。見張りと頁の行き先の台帳が読む）。失敗しても続ける
        for p in figure_pages:
            page_no = int(p["page"])
            await reporter.report(
                "PAGE_IMPORT", 5 + int(done / max(total, 1) * 70),
                f"{page_no}頁目（断面図・詳細図）の図を読んでいます",
                extra={"current_page": page_no, "total_pages": total, "pages": page_results})
            entry = {"page": page_no, "role": p["role"], "status": "running"}
            try:
                from src.services.reading.sections import read_figure_import_page
                await reporter.ensure_active()
                if spend is not None:
                    spend.start_page(page_no)
                entry.update(await read_figure_import_page(
                    db, project_id, drawing_id, p.get("floor_id"), page_no, content, ai, progress=reporter))
                stopped = spend.page_failure() if spend is not None else None
                if stopped is not None:
                    # 費用の上限で要求を止めた頁は、頁ごと失敗にする（途中まで読んだ図を「読んだ」と見せない）
                    entry = {"page": page_no, "role": p["role"], "status": "failed",
                             "errors": [{"code": stopped["error_code"], "message": stopped["error"]}]}
                    mark_cost_stop(entry, p)
                else:
                    all_warnings.extend(entry.get("warnings") or [])
            except TaskInactiveError:
                await db.rollback()
                raise
            except Exception as e:
                logger.exception(f"断面図・詳細図 {page_no} 頁の読みに失敗")
                await db.rollback()
                stopped = spend.page_failure() if spend is not None else None
                entry.update(status="failed", errors=[
                    {"code": stopped["error_code"], "message": stopped["error"]} if stopped is not None
                    else {"code": "E_INTERNAL", "message": str(e)}])
                mark_cost_stop(entry, p)
            page_results.append(entry)
            done += 1

        # --- 3. 最後に1回だけ立体計算＋型枠面積（頁数×数分への悪化を構造的に防ぐ） ---
        imported_ok = [r for r in page_results
                       if r["role"] == "FLOOR_PLAN" and r["status"] == "done"]
        calc_result = None
        calc_error: Exception | None = None
        vertical_decision = None
        if imported_ok:
            # --- 2.5 伏図の柱・壁の階の候補（設定が未設定＝自動の案件）。柱リストの階と、読んだ柱の符号を突き合わせて
            #     候補を残す。部材は動かさない（人が取込の画面で選んでから、取り込み直す）
            try:
                from src.core.error_codes import user_message as _vertical_message
                from src.services import plan_vertical_members
                vertical_decision = await plan_vertical_members.suggest_for_project(db, project_id)
                if vertical_decision is not None:
                    await db.commit()
                    if vertical_decision.get("value") == plan_vertical_members.BELOW:
                        all_warnings.append({
                            "code": "W_PLAN_VERTICALS_SUGGEST", "severity": "review",
                            "message": _vertical_message("W_PLAN_VERTICALS_SUGGEST",
                                                         reason=vertical_decision.get("reason") or ""),
                            "detail": vertical_decision,
                        })
            except Exception:
                # 候補の判定の失敗で、取り込んだ頁を失敗にしない
                logger.exception("伏図の柱・壁の階の候補の判定に失敗")
                await db.rollback()
            await reporter.ensure_active()
            await reporter.report(
                "CALC", 80, "立体計算を実行しています（最も時間がかかる工程です）",
                extra={"total_pages": total, "pages": page_results})
            try:
                calc_result = await SpatialCalculationServiceV2.run_full_pipeline(
                    db, project_id,
                )
            except Exception as exc:
                # 頁ごとのcommit済み成果は消せないし、消すべきでもない。
                # 最終計算だけをpartialとして申告し、同じ図面の再取込を促さない。
                logger.exception("一括取込の最終計算に失敗（頁成果は保存済み）")
                await db.rollback()
                calc_error = exc
                all_warnings.append({
                    "code": "E_BATCH_FINAL_CALC",
                    "severity": "warning",
                    "message": _FINAL_CALC_WARNING,
                    "detail": str(exc),
                })
            # 立体計算できなかった部材（計算は止めない。ほかの部材の数量は出ている）。件数と名前を警告に出す
            failed_members = (calc_result.get("geometry_failed_members") or []
                              if isinstance(calc_result, dict) else [])
            if failed_members:
                from src.tasks.calculation_tasks import GEOMETRY_FAILED_LIST_LIMIT, geometry_failure_message
                all_warnings.append({
                    "code": "W_CALC_MEMBERS_FAILED",
                    "severity": "warning",
                    "message": geometry_failure_message(failed_members),
                    "detail": {"count": len(failed_members),
                               "members": failed_members[:GEOMETRY_FAILED_LIST_LIMIT]},
                })

        # --- 最終ステータス（沈黙させない: 部分失敗・警告は success と別の顔にする） ---
        ok_count = len([r for r in page_results if r["status"] == "done"])
        if ok_count == 0:
            task_status = "FAILED"
            result_status = "failed"
            message = "すべての頁の取り込みに失敗しました"
        elif calc_error is not None or any(r.get("partial") for r in page_results):
            task_status = "COMPLETED"
            result_status = "partial"
            message = _FINAL_CALC_WARNING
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

        credit_balance_failed = any(
            error.get("code") == "E_AI_CREDIT_BALANCE"
            for page in page_results for error in page.get("errors", [])
            if isinstance(error, dict)
        )
        if credit_balance_failed:
            from src.core.error_codes import user_message as _credit_message

            credit_notice = _credit_message("E_AI_CREDIT_BALANCE")
            message = credit_notice if ok_count == 0 else f"{message}。{credit_notice}"

        cost_limit = None
        if cost_pages:
            from src.services.import_resume import stopped_import
            cost_limit = await stopped_import(
                db, spend, drawing_id=drawing_id, mode=mode, default_floor_id=default_floor_id,
                pages=cost_pages, stops=cost_stops, replaced_floors=replaced_floors)
            message = (f"AIの費用の上限で、{len(cost_pages)}頁の読み取りを止めました（続きから読み取れます）"
                       if len(cost_pages) == len(page_results) else
                       message + f"。{len(cost_pages)}頁は、AIの費用の上限で止めました")

        return {
            "task_status": task_status,
            "result": {
                "progress": 100, "phase": "DONE",
                "status": result_status, "message": message,
                "pages": page_results, "total_pages": total,
                "warnings": all_warnings,
                "members_created": sum(r.get("members_created", 0) for r in page_results),
                "schedule_matched": sum(r.get("schedule_matched", 0) for r in page_results),
                "data_committed": ok_count > 0,
                "calculation_completed": bool(imported_ok) and calc_error is None,
                "calculation": (calc_result or {}).get("status")
                if isinstance(calc_result, dict) else None,
                # 伏図の柱・壁の階の候補（値・理由・票）。候補が無い時は None。部材は動かしていない
                "plan_vertical_members": vertical_decision,
                "warning": (
                    _FINAL_CALC_WARNING if result_status == "partial"
                    else (all_warnings[0]["message"] if all_warnings else None)
                ),
                "error_code": (
                    "E_AI_CREDIT_BALANCE" if credit_balance_failed
                    else "E_BATCH_FINAL_CALC" if calc_error else None
                ),
                # 費用の上限で止めた頁（続きから読む材料）。止めていなければ None
                "cost_limit": cost_limit,
                # 取込の最初に読んだ工区の図（読まなかった時は None。全文は案件の設定 work_zone_reading）
                "work_zone_reading": None if work_zone_reading is None else {
                    "written": work_zone_reading.get("written"), "reason": work_zone_reading.get("reason"),
                    "requests": sum(d.get("requests") or 0 for d in work_zone_reading.get("drawings") or [])},
            },
        }
