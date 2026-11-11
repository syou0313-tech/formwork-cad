"""Celery積算taskの一度だけ実行・状態CAS契約。"""

import asyncio
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from src.config import settings
from src.db.models import BackgroundTask, Project, TaskStatus
from src.tasks.calculation_tasks import (
    build_ai_import_task_completion,
    calculate_project_geometries,
    claim_pending_background_task,
    complete_running_ai_import_task,
    complete_running_background_task,
    fail_active_background_task,
)


def _task(status: TaskStatus, result: dict | None = None) -> BackgroundTask:
    return BackgroundTask(
        id=uuid4(),
        name=f"Calculate Quantities for Project {uuid4()}",
        status=status,
        result=result or {"progress": 0},
    )


def _test_db_url(async_db_engine) -> str:
    return async_db_engine.url.render_as_string(hide_password=False)


def _optimized_result(*, skipped: bool = True) -> dict:
    return {
        "skipped": skipped,
        "mode": "optimized",
        "execution_time_ms": 12,
        "cache_ineligible_count": 0,
    }


def _estimation_result() -> dict:
    return {"summary": {"total_formwork": 12.5}, "results": []}


class TestAiImportTaskCompletion:
    def test_partial_mapping_preserves_saved_result_contract(self):
        status, error, payload = build_ai_import_task_completion({
            "status": "PARTIAL",
            "data_committed": True,
            "calculation_completed": False,
            "members_created": 9,
            "snapshot_id": "snapshot-1",
            "warning": "保存済みです。同じ図面を再取込せず再計算してください。",
            "error_code": "E_IMPORT_POST_COMMIT",
        })

        assert status == TaskStatus.COMPLETED
        assert error is None
        assert payload["status"] == "partial"
        assert payload["data_committed"] is True
        assert payload["calculation_completed"] is False
        assert payload["members_created"] == 9
        assert payload["snapshot_id"] == "snapshot-1"
        assert "再取込せず" in payload["warning"]

    def test_tiled_diagnostics_are_preserved_in_completion_payload(self):
        tiled_import = {"tile_count": 6, "duplicate_count": 12}
        tile_findings = [{
            "code": "W_TILE_CONFLICT",
            "severity": "review",
            "message": "重複タイルを確認してください",
        }]

        status, error, payload = build_ai_import_task_completion({
            "status": "SUCCESS",
            "data_committed": True,
            "tiled_import": tiled_import,
            "tile_findings": tile_findings,
            "warnings": tile_findings,
        })

        assert status == TaskStatus.COMPLETED
        assert error is None
        assert payload["tiled_import"] == tiled_import
        assert payload["tile_findings"] == tile_findings

    def test_ai_import_tasks_share_the_configured_time_limit(self):
        """単頁・一括・頁の判定は同じ上限（設定値）を使う。処理ごとに別の短い上限へ戻さない。

        2026-11-11 まで一括取込は 60 分・頁の判定は 15 分で、1 頁の読取に 8〜10 分かかる実図面
        （伏図と断面リストで 13 頁）は途中で打ち切られていた。
        """
        from src.config import settings
        from src.tasks.calculation_tasks import (
            classify_drawing_pages_task, import_ai_batch_task, import_ai_layout_task,
        )

        limit = settings.IMPORT_TASK_TIME_LIMIT_SECONDS
        # 13 頁 × 10 分 = 130 分を十分に超えること（実質なしの意図を、値が小さく戻されたら気づけるようにする）
        assert limit >= 6 * 3600
        for task in (import_ai_layout_task, import_ai_batch_task, classify_drawing_pages_task):
            assert task.soft_time_limit == limit
            # 強制終了は、穏やかな打ち切り（後始末ができる）より後に来ること
            assert task.time_limit == limit + 60

    def test_calculation_task_uses_the_configured_time_limit(self):
        """積算の上限も設定値（実質なし）を使う。30 分の固定値へ戻さない。

        2026-11-11 まで 30 分（画面は 35 分で打ち切り）で、実務の構造図（2 階ぶん 904 部材で 18 分 47 秒）は
        6 階ぶんが収まらなかった。
        """
        from src.config import settings
        from src.tasks.calculation_tasks import calculate_project_geometries

        limit = settings.CALCULATION_TASK_TIME_LIMIT_SECONDS
        assert limit >= 6 * 3600
        assert calculate_project_geometries.soft_time_limit == limit
        assert calculate_project_geometries.time_limit == limit + 60
        # 経過の実況は、画面の見張り（5 分）より十分短い間隔で書く
        assert 5 <= settings.CALCULATION_PROGRESS_NOTE_INTERVAL_SECONDS <= 60

    def test_long_tasks_are_not_redelivered_while_they_run(self):
        """処理の完了後に受領を確認する作りなので、配り直しまでの時間は、処理の時間の上限より長いこと。

        Redis の既定は 1 時間で、それを超える取込・積算は走っている最中に別の枠へ配り直される
        （配り直された方は無視されるが、処理担当の枠を使う）。
        """
        from src.celery_app import celery_app
        from src.config import settings

        longest = max(settings.IMPORT_TASK_TIME_LIMIT_SECONDS, settings.CALCULATION_TASK_TIME_LIMIT_SECONDS)
        assert celery_app.conf.task_acks_late is True
        for options in (celery_app.conf.broker_transport_options, celery_app.conf.result_backend_transport_options):
            assert options["visibility_timeout"] > longest
        assert celery_app.conf.visibility_timeout > longest

    async def test_cancelled_terminal_row_wins_over_import_completion(
        self, async_db_session,
    ):
        cancelled = {
            "progress": 100,
            "status": "cancelled",
            "message": "中止済み",
            "data_may_be_partial": True,
        }
        row = _task(TaskStatus.FAILED, cancelled)
        async_db_session.add(row)
        await async_db_session.commit()

        changed = await complete_running_ai_import_task(
            async_db_session,
            row.id,
            {"status": "PARTIAL", "data_committed": True},
        )

        assert changed is False
        stored = await _load_task(async_db_session, row.id)
        assert stored.status == TaskStatus.FAILED
        assert stored.result == cancelled


async def _run_worker(
    project_id,
    task_record_id,
    db_url: str,
):
    with (
        patch.object(settings, "DATABASE_URL", db_url),
        patch.object(calculate_project_geometries, "update_state"),
    ):
        return await asyncio.to_thread(
            calculate_project_geometries.run,
            str(project_id),
            False,
            str(task_record_id) if task_record_id is not None else None,
        )


async def _set_task_status(
    db_url: str,
    task_id,
    status: TaskStatus,
    result: dict,
) -> None:
    """worker側event loopから、別接続でユーザー中止を再現する。"""
    engine = create_async_engine(db_url)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with session_factory() as db:
            await db.execute(
                update(BackgroundTask)
                .where(BackgroundTask.id == task_id)
                .values(status=status, result=result, error="cancelled by user")
            )
            await db.commit()
    finally:
        await engine.dispose()


async def _load_task(db, task_id) -> BackgroundTask:
    db.expire_all()
    return (
        await db.execute(select(BackgroundTask).where(BackgroundTask.id == task_id))
    ).scalar_one()


class TestCalculationTaskStateCas:
    async def test_pending_task_can_be_claimed_only_once_concurrently(
        self, async_db_session, async_session_factory,
    ):
        row = _task(TaskStatus.PENDING)
        async_db_session.add(row)
        await async_db_session.commit()

        async def claim_once() -> bool:
            async with async_session_factory() as db:
                return await claim_pending_background_task(db, row.id)

        outcomes = await asyncio.gather(claim_once(), claim_once())

        assert sorted(outcomes) == [False, True]
        stored = await _load_task(async_db_session, row.id)
        assert stored.status == TaskStatus.RUNNING

    @pytest.mark.parametrize(
        ("label", "status", "result"),
        [
            ("duplicate", TaskStatus.RUNNING, {"progress": 25}),
            ("completed", TaskStatus.COMPLETED, {"status": "success"}),
            ("failed", TaskStatus.FAILED, {"status": "failed"}),
            ("cancelled", TaskStatus.FAILED, {"status": "cancelled"}),
        ],
    )
    async def test_non_pending_delivery_stops_before_business_work(
        self,
        async_db_session,
        async_db_engine,
        label,
        status,
        result,
    ):
        row = _task(status, result)
        async_db_session.add(row)
        await async_db_session.commit()
        pipeline = AsyncMock()
        estimation = AsyncMock()
        fallback = AsyncMock()

        with (
            patch(
                "src.services.spatial_calculation_service_v2."
                "SpatialCalculationServiceV2.run_optimized_pipeline",
                pipeline,
            ),
            patch(
                "src.services.estimation_service.EstimationService.calculate_project",
                estimation,
            ),
            patch(
                "src.tasks.calculation_tasks.run_legacy_geometry_fallback",
                fallback,
            ),
        ):
            outcome = await _run_worker(
                uuid4(), row.id, _test_db_url(async_db_engine),
            )

        assert outcome["status"] == "ignored", label
        pipeline.assert_not_awaited()
        estimation.assert_not_awaited()
        fallback.assert_not_awaited()

    async def test_missing_task_record_stops_before_business_work(
        self, async_db_engine,
    ):
        pipeline = AsyncMock()
        with patch(
            "src.services.spatial_calculation_service_v2."
            "SpatialCalculationServiceV2.run_optimized_pipeline",
            pipeline,
        ):
            outcome = await _run_worker(
                uuid4(), uuid4(), _test_db_url(async_db_engine),
            )

        assert outcome["status"] == "ignored"
        pipeline.assert_not_awaited()

    @pytest.mark.parametrize("terminal", [TaskStatus.COMPLETED, TaskStatus.FAILED])
    async def test_completion_and_failure_cas_preserve_terminal_rows(
        self, async_db_session, terminal,
    ):
        original = {"status": "cancelled" if terminal == TaskStatus.FAILED else "success"}
        row = _task(terminal, original)
        async_db_session.add(row)
        await async_db_session.commit()

        completed = await complete_running_background_task(
            async_db_session,
            row.id,
            {"status": "success", "message": "must not win"},
        )
        failed = await fail_active_background_task(
            async_db_session,
            row.id,
            "must not win",
        )

        assert completed is False
        assert failed is False
        stored = await _load_task(async_db_session, row.id)
        assert stored.status == terminal
        assert stored.result == original


class TestCalculationTaskCancellationRaces:
    async def test_cancel_during_main_completion_is_preserved(
        self, async_db_session, async_db_engine,
    ):
        row = _task(TaskStatus.PENDING)
        async_db_session.add(row)
        await async_db_session.commit()
        db_url = _test_db_url(async_db_engine)
        cancelled = {"progress": 100, "status": "cancelled", "message": "中止"}

        async def calculate_then_cancel(**_kwargs):
            await _set_task_status(
                db_url, row.id, TaskStatus.FAILED, cancelled,
            )
            return _optimized_result()

        with (
            patch(
                "src.services.spatial_calculation_service_v2."
                "SpatialCalculationServiceV2.run_optimized_pipeline",
                AsyncMock(side_effect=calculate_then_cancel),
            ),
            patch(
                "src.services.estimation_service.EstimationService.calculate_project",
                AsyncMock(return_value=_estimation_result()),
            ),
        ):
            outcome = await _run_worker(uuid4(), row.id, db_url)

        assert outcome["status"] == "success"
        stored = await _load_task(async_db_session, row.id)
        assert stored.status == TaskStatus.FAILED
        assert stored.result == cancelled

    async def test_cancel_during_fallback_completion_is_preserved(
        self, async_db_session, async_db_engine,
    ):
        row = _task(TaskStatus.PENDING)
        async_db_session.add(row)
        await async_db_session.commit()
        db_url = _test_db_url(async_db_engine)
        cancelled = {"progress": 100, "status": "cancelled", "message": "中止"}

        async def fallback_then_cancel(*_args, **_kwargs):
            await _set_task_status(
                db_url, row.id, TaskStatus.FAILED, cancelled,
            )
            return {
                "net_updated": 2,
                "formwork_updated": 2,
                "estimation_ok": True,
                "estimation_error": None,
                "cache_ineligible_count": 0,
                "stale_cleared": True,
            }

        with (
            patch(
                "src.services.spatial_calculation_service_v2."
                "SpatialCalculationServiceV2.run_optimized_pipeline",
                AsyncMock(side_effect=RuntimeError("optimized failed")),
            ),
            patch(
                "src.tasks.calculation_tasks.run_legacy_geometry_fallback",
                AsyncMock(side_effect=fallback_then_cancel),
            ),
        ):
            outcome = await _run_worker(uuid4(), row.id, db_url)

        assert outcome["mode"] == "legacy_fallback"
        stored = await _load_task(async_db_session, row.id)
        assert stored.status == TaskStatus.FAILED
        assert stored.result == cancelled

    async def test_cancel_during_failure_is_preserved(
        self, async_db_session, async_db_engine,
    ):
        row = _task(TaskStatus.PENDING)
        async_db_session.add(row)
        await async_db_session.commit()
        db_url = _test_db_url(async_db_engine)
        cancelled = {"progress": 100, "status": "cancelled", "message": "中止"}

        async def cancel_then_fail(*_args, **_kwargs):
            await _set_task_status(
                db_url, row.id, TaskStatus.FAILED, cancelled,
            )
            raise RuntimeError("fallback failed")

        with (
            patch(
                "src.services.spatial_calculation_service_v2."
                "SpatialCalculationServiceV2.run_optimized_pipeline",
                AsyncMock(side_effect=RuntimeError("optimized failed")),
            ),
            patch(
                "src.tasks.calculation_tasks.run_legacy_geometry_fallback",
                AsyncMock(side_effect=cancel_then_fail),
            ),
        ):
            with pytest.raises(RuntimeError, match="optimized failed"):
                await _run_worker(uuid4(), row.id, db_url)

        stored = await _load_task(async_db_session, row.id)
        assert stored.status == TaskStatus.FAILED
        assert stored.result == cancelled


class TestCalculationTaskResultTruth:
    async def test_legacy_delivery_runs_without_touching_unrelated_task(
        self, async_db_session, async_db_engine,
    ):
        unrelated = _task(
            TaskStatus.COMPLETED,
            {"status": "warning", "warnings": [{"code": "W_IMPORT"}]},
        )
        async_db_session.add(unrelated)
        await async_db_session.commit()
        pipeline = AsyncMock(return_value=_optimized_result())

        with (
            patch(
                "src.services.spatial_calculation_service_v2."
                "SpatialCalculationServiceV2.run_optimized_pipeline",
                pipeline,
            ),
            patch(
                "src.services.estimation_service.EstimationService.calculate_project",
                AsyncMock(return_value=_estimation_result()),
            ),
        ):
            outcome = await _run_worker(
                uuid4(), None, _test_db_url(async_db_engine),
            )

        assert outcome["status"] == "success"
        pipeline.assert_awaited_once()
        stored = await _load_task(async_db_session, unrelated.id)
        assert stored.status == TaskStatus.COMPLETED
        assert stored.result == unrelated.result

    async def test_main_a_failure_is_completed_warning_with_detail(
        self, async_db_session, async_db_engine,
    ):
        row = _task(TaskStatus.PENDING)
        async_db_session.add(row)
        await async_db_session.commit()
        fallback = AsyncMock()

        with (
            patch(
                "src.services.spatial_calculation_service_v2."
                "SpatialCalculationServiceV2.run_optimized_pipeline",
                AsyncMock(return_value=_optimized_result(skipped=False)),
            ),
            patch(
                "src.services.estimation_service.EstimationService.calculate_project",
                AsyncMock(side_effect=RuntimeError("A formula unavailable")),
            ),
            patch(
                "src.tasks.calculation_tasks.run_legacy_geometry_fallback",
                fallback,
            ),
        ):
            await _run_worker(uuid4(), row.id, _test_db_url(async_db_engine))

        fallback.assert_not_awaited()
        stored = await _load_task(async_db_session, row.id)
        assert stored.status == TaskStatus.COMPLETED
        assert stored.result["status"] == "warning"
        assert "B" in stored.result["message"]
        assert "A" in stored.result["message"]
        assert "要再計算" in stored.result["message"]
        assert stored.result["estimation_a"]["error"] == "A formula unavailable"
        assert stored.result["stale_cleared"] is False

    async def test_clean_cache_hit_a_failure_persists_stale_marker_and_warning(
        self,
        async_db_session,
        async_db_engine,
        test_organization,
        test_user,
    ):
        """B cache-hitでもA失敗なら、DB上の案件を実際に要再計算へ戻す。"""
        project = Project(
            id=uuid4(),
            name="clean cache-hit A failure",
            organization_id=test_organization.id,
            created_by=test_user.id,
            settings={"status": "draft"},
        )
        project_id = project.id
        row = _task(TaskStatus.PENDING)
        async_db_session.add_all([project, row])
        await async_db_session.commit()
        assert project.calculation_stale_at is None

        with (
            patch(
                "src.services.spatial_calculation_service_v2."
                "SpatialCalculationServiceV2.run_optimized_pipeline",
                AsyncMock(return_value=_optimized_result(skipped=True)),
            ),
            patch(
                "src.services.estimation_service.EstimationService.calculate_project",
                AsyncMock(side_effect=RuntimeError("cache-hit A failed")),
            ),
        ):
            outcome = await _run_worker(
                project_id,
                row.id,
                _test_db_url(async_db_engine),
            )

        stored_task = await _load_task(async_db_session, row.id)
        stale_at, stale_reason = (
            await async_db_session.execute(
                select(
                    Project.calculation_stale_at,
                    Project.calculation_stale_reason,
                ).where(Project.id == project_id)
            )
        ).one()

        assert outcome["status"] == "warning"
        assert stored_task.status == TaskStatus.COMPLETED
        assert stored_task.result["status"] == "warning"
        assert stored_task.result["estimation_a"]["error"] == "cache-hit A failed"
        assert stored_task.result["stale_cleared"] is False
        assert stale_at is not None
        assert "A式" in stale_reason
        assert "要再計算" in stale_reason

    async def test_fallback_a_failure_is_completed_warning_with_detail(
        self, async_db_session, async_db_engine,
    ):
        row = _task(TaskStatus.PENDING)
        async_db_session.add(row)
        await async_db_session.commit()

        with (
            patch(
                "src.services.spatial_calculation_service_v2."
                "SpatialCalculationServiceV2.run_optimized_pipeline",
                AsyncMock(side_effect=RuntimeError("optimized failed")),
            ),
            patch(
                "src.tasks.calculation_tasks.run_legacy_geometry_fallback",
                AsyncMock(return_value={
                    "net_updated": 3,
                    "formwork_updated": 3,
                    "estimation_ok": False,
                    "estimation_error": "fallback A failed",
                    "cache_ineligible_count": 0,
                    "stale_cleared": False,
                }),
            ),
        ):
            await _run_worker(uuid4(), row.id, _test_db_url(async_db_engine))

        stored = await _load_task(async_db_session, row.id)
        assert stored.status == TaskStatus.COMPLETED
        assert stored.result["status"] == "warning"
        assert "B" in stored.result["message"]
        assert "A" in stored.result["message"]
        assert "要再計算" in stored.result["message"]
        assert stored.result["estimation_a"]["error"] == "fallback A failed"
        assert stored.result["stale_cleared"] is False


@pytest.mark.parametrize("outcome", ["success", "ignored", "failure"])
async def test_worker_disposes_its_engine_on_every_exit(
    async_db_session,
    async_db_engine,
    outcome,
):
    initial = TaskStatus.COMPLETED if outcome == "ignored" else TaskStatus.PENDING
    row = _task(initial)
    async_db_session.add(row)
    await async_db_session.commit()
    disposed = []
    original_dispose = AsyncEngine.dispose

    async def tracked_dispose(engine, *args, **kwargs):
        disposed.append(engine)
        return await original_dispose(engine, *args, **kwargs)

    pipeline = (
        AsyncMock(side_effect=RuntimeError("optimized failed"))
        if outcome == "failure"
        else AsyncMock(return_value=_optimized_result())
    )
    fallback = AsyncMock(side_effect=RuntimeError("fallback failed"))

    with (
        patch.object(AsyncEngine, "dispose", tracked_dispose),
        patch(
            "src.services.spatial_calculation_service_v2."
            "SpatialCalculationServiceV2.run_optimized_pipeline",
            pipeline,
        ),
        patch(
            "src.services.estimation_service.EstimationService.calculate_project",
            AsyncMock(return_value=_estimation_result()),
        ),
        patch(
            "src.tasks.calculation_tasks.run_legacy_geometry_fallback",
            fallback,
        ),
    ):
        if outcome == "failure":
            with pytest.raises(RuntimeError, match="optimized failed"):
                await _run_worker(
                    uuid4(), row.id, _test_db_url(async_db_engine),
                )
        else:
            await _run_worker(uuid4(), row.id, _test_db_url(async_db_engine))

    # Ignored delivery opens no progress pool; active work owns both pools.
    assert len(disposed) == (1 if outcome == "ignored" else 2)
    assert len({id(engine) for engine in disposed}) == len(disposed)


async def test_progress_pool_cleanup_error_preserves_completed_business_result(async_db_session, async_db_engine):
    row = _task(TaskStatus.PENDING)
    async_db_session.add(row)
    await async_db_session.commit()
    disposed = []
    original = AsyncEngine.dispose
    async def dispose(engine, *args, **kwargs):
        disposed.append(engine)
        await original(engine, *args, **kwargs)
        if len(disposed) == 1:
            raise RuntimeError("progress pool close failed")
    with (patch.object(AsyncEngine, "dispose", dispose),
          patch("src.services.spatial_calculation_service_v2.SpatialCalculationServiceV2.run_optimized_pipeline", AsyncMock(return_value=_optimized_result())),
          patch("src.services.estimation_service.EstimationService.calculate_project", AsyncMock(return_value=_estimation_result()))):
        result = await _run_worker(uuid4(), row.id, _test_db_url(async_db_engine))
    assert result["status"] == "success"
    assert len(disposed) == 2 and disposed[0] is not disposed[1]
    assert (await _load_task(async_db_session, row.id)).status == TaskStatus.COMPLETED
