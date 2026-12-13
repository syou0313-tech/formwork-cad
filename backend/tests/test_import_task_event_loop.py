"""Single-page worker lifecycle: pooled connections never cross event loops."""
import asyncio
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy import text

from src.config import settings
from src.services.import_pipeline_service import ImportPipelineService
from src.tasks import calculation_tasks as tasks


class LoopBoundEngine:
    """Use a real asyncio Future to reproduce a pooled driver's loop affinity."""

    def __init__(self):
        self.owner = None
        self.disposed = False
        self.loop_errors = []
        self.operations = []

    async def touch(self, operation):
        loop = asyncio.get_running_loop()
        self.operations.append(operation)
        if self.owner is None:
            self.owner = loop
        elif self.owner is not loop:
            self.loop_errors.append(operation)
            await self.owner.create_future()  # Python raises the actual cross-loop error.

    async def dispose(self):
        await self.touch("dispose")
        self.disposed = True


class LoopBoundSession:
    def __init__(self, engine):
        self.engine = engine

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    async def execute(self, statement, *_args, **_kwargs):
        await self.engine.touch(str(statement))
        return SimpleNamespace(scalar_one_or_none=lambda: uuid4())

    async def commit(self):
        await self.engine.touch("commit")


@pytest.fixture
def worker(monkeypatch):
    engines = []
    state = SimpleNamespace(claimed=True, pipeline_error=None, pipeline_calls=0)

    def create_engine(*_args, **_kwargs):
        engine = LoopBoundEngine()
        engines.append(engine)
        return engine

    monkeypatch.setattr("sqlalchemy.ext.asyncio.create_async_engine", create_engine)
    monkeypatch.setattr("sqlalchemy.orm.sessionmaker",
                        lambda engine, **_kwargs: lambda: LoopBoundSession(engine))
    monkeypatch.setattr(tasks.import_ai_layout_task, "update_state", lambda **_kwargs: None)

    async def claim(db, _task_id):
        await db.execute("claim")
        await db.commit()
        return state.claimed

    async def pipeline(**kwargs):
        state.pipeline_calls += 1
        await kwargs["db"].execute("pipeline")
        if state.pipeline_error:
            raise state.pipeline_error
        return {"status": "SUCCESS", "members_created": 2,
                "data_committed": True, "calculation_completed": True}

    async def complete(db, _task_id, _result):
        await db.execute("complete")
        await db.commit()
        return True

    monkeypatch.setattr(tasks, "claim_pending_background_task", claim)
    monkeypatch.setattr(ImportPipelineService, "run_import_pipeline", pipeline)
    monkeypatch.setattr(tasks, "complete_running_ai_import_task", complete)
    return state, engines


def run_worker(path, *, preserve_file=False, task_id=None):
    return tasks.import_ai_layout_task.run(
        str(uuid4()), str(uuid4()), str(path), False, 1,
        task_id or str(uuid4()), "append", preserve_file, None,
    )


def assert_same_loop_cleanup(engines):
    assert engines and all(engine.disposed for engine in engines)
    assert all(not engine.loop_errors for engine in engines)
    assert len({engine.owner for engine in engines}) == 1
    assert engines[0].owner.is_closed()


@pytest.mark.parametrize("preserve_file", [False, True])
def test_claim_pipeline_progress_and_disposal_share_loop(worker, tmp_path, preserve_file):
    state, engines = worker
    path = tmp_path / "drawing.pdf"
    path.write_bytes(b"synthetic fixture; not passed to AI")
    result = run_worker(path, preserve_file=preserve_file)
    assert result["status"] == "success"
    assert state.pipeline_calls == 1
    assert len(engines) == 2  # Business and pg_temp-safe progress pools stay separate.
    assert engines[0].operations[:2] == ["claim", "commit"]
    assert "pipeline" in engines[0].operations and "complete" in engines[0].operations
    assert path.exists() is preserve_file
    assert_same_loop_cleanup(engines)


def test_duplicate_delivery_keeps_input_and_disposes_on_claim_loop(worker, tmp_path):
    state, engines = worker
    state.claimed = False
    path = tmp_path / "first-delivery-owned.pdf"
    path.write_bytes(b"do not read or delete")
    assert run_worker(path)["status"] == "ignored"
    assert state.pipeline_calls == 0
    assert path.read_bytes() == b"do not read or delete"
    assert len(engines) == 1
    assert_same_loop_cleanup(engines)


def test_pipeline_failure_keeps_original_error_and_cleans_every_pool(worker, tmp_path, monkeypatch):
    state, engines = worker
    states = []
    monkeypatch.setattr(tasks.import_ai_layout_task, "update_state", lambda **k: states.append(k["state"]))
    state.pipeline_error = ValueError("synthetic pipeline failure")
    path = tmp_path / "failed.pdf"
    path.write_bytes(b"synthetic")
    with pytest.raises(ValueError, match="synthetic pipeline failure"):
        run_worker(path)
    assert "FAILURE" not in states
    assert state.pipeline_calls == 1
    assert not path.exists()
    assert len(engines) == 3  # Dedicated failure writer is also closed on this loop.
    assert any("UPDATE background_tasks" in sql for sql in engines[2].operations)
    assert_same_loop_cleanup(engines)


def test_missing_input_after_claim_uses_same_loop_for_failure_cleanup(worker, tmp_path):
    state, engines = worker
    with pytest.raises(FileNotFoundError):
        run_worker(tmp_path / "missing.pdf")
    assert state.pipeline_calls == 0
    assert len(engines) == 2
    assert_same_loop_cleanup(engines)


@pytest.mark.parametrize("pipeline_fails", [False, True])
def test_cleanup_error_does_not_replace_business_outcome(worker, tmp_path, monkeypatch,
                                                        pipeline_fails):
    state, engines = worker
    path = tmp_path / "cleanup.pdf"
    path.write_bytes(b"synthetic")
    if pipeline_fails:
        state.pipeline_error = ValueError("business failure")
    dispose = LoopBoundEngine.dispose

    async def failing_dispose(engine):
        await dispose(engine)
        raise RuntimeError("cleanup failure")

    monkeypatch.setattr(LoopBoundEngine, "dispose", failing_dispose)
    if pipeline_fails:
        with pytest.raises(ValueError, match="business failure"):
            run_worker(path)
    else:
        assert run_worker(path)["status"] == "success"
    assert not path.exists()
    assert_same_loop_cleanup(engines)


def test_legacy_delivery_without_task_record_still_closes_business_pool(worker, tmp_path):
    state, engines = worker
    path = tmp_path / "legacy.pdf"
    path.write_bytes(b"synthetic")
    result = tasks.import_ai_layout_task.run(str(uuid4()), str(uuid4()), str(path))
    assert result["status"] == "success"
    assert state.pipeline_calls == 1
    # 進捗の行が無い呼出しでも、費用の記録（ai_spend）の接続を別に持つ（2026-11-25）。進捗は書かず、必ず閉じる
    assert len(engines) == 2 and "claim" not in engines[0].operations
    assert engines[1].operations in ([], ["dispose"])
    assert "complete" not in engines[0].operations
    assert not path.exists()
    assert_same_loop_cleanup(engines)


def test_real_asyncpg_pool_survives_claim_then_pipeline(monkeypatch, tmp_path):
    """Opt-in disposable DB only; real pooled SELECTs, no business data or AI."""
    url = os.environ.get("IMPORT_LOOP_TEST_DATABASE_URL")
    if not url:
        pytest.skip("dedicated disposable import-loop database not configured")
    from sqlalchemy.engine import make_url
    parsed = make_url(url)
    assert parsed.host == "auditdb" and parsed.database == "formwork_test_import_loop"
    monkeypatch.setattr(settings, "DATABASE_URL", url)
    monkeypatch.setattr(tasks.import_ai_layout_task, "update_state", lambda **_kwargs: None)
    calls = []

    async def claim(db, _task_id):
        assert (await db.execute(text("SELECT 1"))).scalar_one() == 1
        await db.commit()
        calls.append("claim")
        return True

    async def pipeline(**kwargs):
        assert (await kwargs["db"].execute(text("SELECT 2"))).scalar_one() == 2
        calls.append("pipeline")
        return {"status": "SUCCESS", "data_committed": False}

    async def complete(db, _task_id, _result):
        assert (await db.execute(text("SELECT 3"))).scalar_one() == 3
        await db.commit()
        calls.append("complete")
        return True

    monkeypatch.setattr(tasks, "claim_pending_background_task", claim)
    monkeypatch.setattr(ImportPipelineService, "run_import_pipeline", pipeline)
    monkeypatch.setattr(tasks, "complete_running_ai_import_task", complete)
    # No background_tasks table is created: progress DB work is excluded from this
    # pooled-driver reproduction; its separate engine is covered by the loop tests.
    monkeypatch.setattr("src.services.task_progress.TaskProgressReporter.report", AsyncMock())
    path = tmp_path / "synthetic.pdf"
    path.write_bytes(b"not a drawing")
    for _ in range(2):
        assert run_worker(path, preserve_file=True)["status"] == "success"
    assert calls == ["claim", "pipeline", "complete"] * 2
