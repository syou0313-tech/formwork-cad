"""走行中積算taskのpartial unique indexと既存重複整理。"""

import importlib.util
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from src.db.models import (
    ACTIVE_CALCULATION_TASK_INDEX_NAME,
    ACTIVE_CALCULATION_TASK_INDEX_PREDICATE,
    BackgroundTask,
    TaskStatus,
)

MIGRATION_PATH = (
    Path(__file__).parents[1]
    / "alembic/versions/20260827_active_calculation_task.py"
)


def _load_migration():
    spec = importlib.util.spec_from_file_location(
        "active_calculation_task_migration",
        MIGRATION_PATH,
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_model_and_migration_use_the_same_partial_index_contract():
    migration = _load_migration()
    index = next(
        item
        for item in BackgroundTask.__table__.indexes
        if item.name == ACTIVE_CALCULATION_TASK_INDEX_NAME
    )

    assert index.unique is True
    assert [column.name for column in index.columns] == ["organization_id", "name"]
    assert str(index.dialect_options["postgresql"]["where"]) == (
        ACTIVE_CALCULATION_TASK_INDEX_PREDICATE
    )
    assert migration.ACTIVE_CALCULATION_TASK_INDEX_NAME == (
        ACTIVE_CALCULATION_TASK_INDEX_NAME
    )
    assert migration.ACTIVE_CALCULATION_TASK_INDEX_PREDICATE == (
        ACTIVE_CALCULATION_TASK_INDEX_PREDICATE
    )
    assert migration.down_revision == "20260826_drawing_validation"


async def test_migration_keeps_oldest_running_and_fails_other_active_duplicates(
    async_db_engine,
    async_db_session,
    test_organization,
):
    migration = _load_migration()
    task_name = "Calculate Quantities for Project 00000000-0000-0000-0000-000000000001"
    base_time = datetime.now(timezone.utc) - timedelta(days=1)

    # Base.metadata.create_allはmodel indexを先に作る。migration直前の本番schemaへ戻す。
    async with async_db_engine.begin() as connection:
        await connection.execute(text(
            f'DROP INDEX "{ACTIVE_CALCULATION_TASK_INDEX_NAME}"'
        ))

    pending_oldest = BackgroundTask(
        organization_id=test_organization.id,
        name=task_name,
        status=TaskStatus.PENDING,
        result={"celery_task_id": "pending-oldest"},
        created_at=base_time,
    )
    running_kept = BackgroundTask(
        organization_id=test_organization.id,
        name=task_name,
        status=TaskStatus.RUNNING,
        result={"celery_task_id": "running-kept"},
        created_at=base_time + timedelta(minutes=1),
    )
    running_newer = BackgroundTask(
        organization_id=test_organization.id,
        name=task_name,
        status=TaskStatus.RUNNING,
        result={"celery_task_id": "running-newer"},
        created_at=base_time + timedelta(minutes=2),
    )
    async_db_session.add_all([pending_oldest, running_kept, running_newer])
    await async_db_session.commit()

    def run_upgrade(sync_connection):
        previous_op = migration.op
        migration.op = Operations(MigrationContext.configure(sync_connection))
        try:
            migration.upgrade()
        finally:
            migration.op = previous_op

    async with async_db_engine.begin() as connection:
        await connection.run_sync(run_upgrade)

    rows = (await async_db_session.execute(
        select(BackgroundTask)
        .where(BackgroundTask.name == task_name)
        .execution_options(populate_existing=True)
    )).scalars().all()
    by_id = {row.id: row for row in rows}

    assert by_id[running_kept.id].status == TaskStatus.RUNNING
    for superseded in (pending_oldest, running_newer):
        row = by_id[superseded.id]
        assert row.status == TaskStatus.FAILED
        assert row.result["error_code"] == migration.DEDUPLICATED_ERROR_CODE
        assert row.result["celery_task_id"] == superseded.result["celery_task_id"]

    async_db_session.add(BackgroundTask(
        organization_id=test_organization.id,
        name=task_name,
        status=TaskStatus.PENDING,
        result={"celery_task_id": "must-conflict"},
    ))
    with pytest.raises(IntegrityError):
        await async_db_session.commit()
    await async_db_session.rollback()
