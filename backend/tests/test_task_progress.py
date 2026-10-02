"""進捗レポーター（WS-C・2026-07-30）の回帰テスト

固定する仕様:
- TaskProgressReporter は background_tasks 行へ RUNNING + progress/phase/message を書く
  （UI がポーリングする行そのもの。celery update_state（Redis）は UI に届かない）
- パイプラインは各段で report を呼び、progress が単調増加する
- レポーター未指定（None）でも従来どおり動く（同期経路・後方互換）
"""
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy import text

from src.db.models import BackgroundTask, TaskStatus
from src.services.import_pipeline_service import ImportPipelineService
from src.services.task_progress import TaskProgressReporter


class _RecordingReporter:
    def __init__(self):
        self.calls: list[tuple[str, int, str]] = []

    async def report(self, phase, progress, message, extra=None):
        self.calls.append((phase, progress, message))

    async def ensure_active(self):
        return None


class TestTaskProgressReporter:
    async def test_writes_running_row(self, async_db_session, async_session_factory):
        row = BackgroundTask(id=uuid4(), name="ai-import-test",
                             status=TaskStatus.PENDING,
                             result={"progress": 0, "message": "キュー投入済み"})
        async_db_session.add(row)
        await async_db_session.commit()

        reporter = TaskProgressReporter(async_session_factory, row.id)
        await reporter.report("AI_EXTRACT", 15, "AIが図面を解析しています")

        got = (await async_db_session.execute(text(
            "SELECT status, result FROM background_tasks WHERE id = :i"),
            {"i": str(row.id)})).first()
        assert got[0] == "RUNNING"
        assert got[1]["progress"] == 15
        assert got[1]["phase"] == "AI_EXTRACT"
        assert "解析" in got[1]["message"]

    async def test_report_merges_without_losing_dispatch_metadata(
        self, async_db_session, async_session_factory,
    ):
        row = BackgroundTask(
            id=uuid4(), name="ai-import-batch-test", status=TaskStatus.PENDING,
            result={
                "progress": 0,
                "celery_task_id": "celery-123",
                "total_pages": 8,
            },
        )
        async_db_session.add(row)
        await async_db_session.commit()

        reporter = TaskProgressReporter(async_session_factory, row.id)
        await reporter.report(
            "PAGE_IMPORT", 25, "2頁目を処理中",
            extra={"current_page": 2},
        )

        got = (await async_db_session.execute(text(
            "SELECT status, result FROM background_tasks WHERE id = :i"
        ), {"i": str(row.id)})).first()
        assert got[0] == "RUNNING"
        assert got[1]["celery_task_id"] == "celery-123"
        assert got[1]["total_pages"] == 8
        assert got[1]["current_page"] == 2

    async def test_report_and_note_do_not_overwrite_terminal_task(
        self, async_db_session, async_session_factory,
    ):
        task_id = uuid4()
        terminal = {
            "progress": 100,
            "status": "cancelled",
            "message": "中止済み",
            "celery_task_id": "celery-123",
        }
        async_db_session.add(BackgroundTask(
            id=task_id, name="ai-import-test", status=TaskStatus.FAILED,
            result=terminal,
        ))
        await async_db_session.commit()

        reporter = TaskProgressReporter(async_session_factory, task_id)
        await reporter.report("REGISTER", 60, "部材を登録しています")
        await reporter.note("AI再試行中")

        got = (await async_db_session.execute(text(
            "SELECT status, result FROM background_tasks WHERE id = :i"
        ), {"i": str(task_id)})).first()
        assert got[0] == "FAILED"
        assert got[1] == terminal

    async def test_ensure_active_raises_for_cancelled_task(
        self, async_db_session, async_session_factory,
    ):
        from src.services.task_progress import TaskInactiveError

        task_id = uuid4()
        async_db_session.add(BackgroundTask(
            id=task_id, name="ai-import-test", status=TaskStatus.FAILED,
            result={"status": "cancelled"},
        ))
        await async_db_session.commit()

        reporter = TaskProgressReporter(async_session_factory, task_id)
        with pytest.raises(TaskInactiveError) as exc_info:
            await reporter.ensure_active()
        assert exc_info.value.cancelled is True

    async def test_report_failure_does_not_raise(self):
        """進捗書込の失敗で本処理を殺さない（セッション工場が壊れていても report は静かに戻る）"""
        def broken_factory():
            raise RuntimeError("db down")
        reporter = TaskProgressReporter(broken_factory, uuid4())
        await reporter.report("CALC", 75, "計算中")  # 例外にならないこと


class TestPipelineProgress:
    async def test_mock_pipeline_reports_monotonic_phases(
        self, async_db_session, test_organization, test_user, monkeypatch,
    ):
        from src.db.models import Floor, Project
        from src.services.spatial_calculation_service_v2 import (
            SpatialCalculationServiceV2,
        )

        monkeypatch.setattr(
            SpatialCalculationServiceV2,
            "run_full_pipeline",
            AsyncMock(return_value={"status": "ok"}),
        )
        project = Project(id=uuid4(), organization_id=test_organization.id,
                          name="進捗テスト", created_by=test_user.id)
        floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
        async_db_session.add_all([project, floor])
        await async_db_session.commit()

        rec = _RecordingReporter()
        result = await ImportPipelineService.run_import_pipeline(
            db=async_db_session, project_id=project.id, image_data=b"",
            floor_id=floor.id, use_mock=True, mode="append", progress=rec,
        )
        assert result["status"] == "SUCCESS"
        phases = [c[0] for c in rec.calls]
        # mock 経路は前処理/AI呼出をスキップするため VALIDATE から始まる
        assert phases == ["VALIDATE", "SCHEDULE_MATCH", "REGISTER", "RESOLVE", "CALC"]
        progresses = [c[1] for c in rec.calls]
        assert progresses == sorted(progresses), "進捗が後退しない"

    async def test_run_calculation_false_skips_calc(
        self, async_db_session, test_organization, test_user,
    ):
        """WS-E の一括取込用: run_calculation=False で立体計算をスキップ"""
        from src.db.models import Floor, Project
        project = Project(id=uuid4(), organization_id=test_organization.id,
                          name="計算スキップテスト", created_by=test_user.id)
        floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
        async_db_session.add_all([project, floor])
        await async_db_session.commit()

        rec = _RecordingReporter()
        result = await ImportPipelineService.run_import_pipeline(
            db=async_db_session, project_id=project.id, image_data=b"",
            floor_id=floor.id, use_mock=True, mode="append",
            progress=rec, run_calculation=False,
        )
        assert result["status"] == "SUCCESS"
        assert result["calculation_result"] == {"skipped": True}
        assert "CALC" not in [c[0] for c in rec.calls]
