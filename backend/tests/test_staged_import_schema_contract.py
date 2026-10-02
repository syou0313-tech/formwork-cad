"""段階取込のORMとAlembic定義が同じ契約を持つことを固定する。"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from typing import Any

import sqlalchemy as sa

from src.db.models import (
    ALLOWED_COLUMN_ROLES,
    COLUMN_ROLE_FOUNDATION,
    COLUMN_ROLE_STOREY,
    COLUMN_ROLE_TOP,
    COLUMN_ROLE_UNKNOWN,
    ImportCandidate,
    ImportSession,
    ImportTileCheckpoint,
    Member,
)

MIGRATION_PATH = (
    Path(__file__).parents[1]
    / "alembic/versions/20260831_staged_import_sessions.py"
)

MEMBER_COLUMN_NAMES = {
    "column_role",
    "bottom_elevation",
    "top_elevation",
    "elevation_reference",
}

MEMBER_CONSTRAINT_NAMES = {
    "ck_members_column_role",
    "ck_members_column_elevation_bounds_paired",
    "ck_members_column_elevation_bounds_ordered",
}


def _load_migration():
    spec = importlib.util.spec_from_file_location(
        "staged_import_sessions_migration",
        MIGRATION_PATH,
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _checks(table: sa.Table) -> dict[str, str]:
    return {
        constraint.name: str(constraint.sqltext)
        for constraint in table.constraints
        if isinstance(constraint, sa.CheckConstraint)
    }


def _normalized_sql(value: str) -> str:
    return re.sub(r"[\s()]", "", value).lower()


def _foreign_key(column: sa.Column[Any]) -> sa.ForeignKey:
    assert len(column.foreign_keys) == 1
    return next(iter(column.foreign_keys))


def _foreign_key_contracts(table: sa.Table) -> set[tuple[str, str, str | None, str | None]]:
    contracts = set()
    for column in table.columns:
        for foreign_key in column.foreign_keys:
            contracts.add((
                column.name,
                foreign_key.target_fullname,
                foreign_key.ondelete,
                foreign_key.constraint.name,
            ))
    return contracts


def _unique_contracts(table: sa.Table) -> set[tuple[str | None, tuple[str, ...]]]:
    return {
        (constraint.name, tuple(column.name for column in constraint.columns))
        for constraint in table.constraints
        if isinstance(constraint, sa.UniqueConstraint)
    }


class _MigrationRecorder:
    def __init__(self) -> None:
        self.metadata = sa.MetaData()
        self.added_columns: dict[tuple[str, str], sa.Column[Any]] = {}
        self.added_checks: dict[tuple[str, str], str] = {}
        self.created_tables: dict[str, sa.Table] = {}
        self.created_indexes: list[tuple[str, str, tuple[str, ...], bool]] = []
        self.downgrade_calls: list[tuple[str, str, str | None]] = []

    def add_column(self, table_name: str, column: sa.Column[Any]) -> None:
        self.added_columns[(table_name, column.name)] = column

    def create_check_constraint(
        self,
        name: str,
        table_name: str,
        condition: str,
    ) -> None:
        self.added_checks[(table_name, name)] = str(condition)

    def create_table(self, name: str, *elements: Any, **kwargs: Any) -> sa.Table:
        table = sa.Table(name, self.metadata, *elements, **kwargs)
        self.created_tables[name] = table
        return table

    def create_index(
        self,
        name: str,
        table_name: str,
        columns: list[str],
        unique: bool = False,
        **_kwargs: Any,
    ) -> None:
        self.created_indexes.append((name, table_name, tuple(columns), unique))

    def drop_index(self, name: str, table_name: str | None = None) -> None:
        self.downgrade_calls.append(("drop_index", name, table_name))

    def drop_table(self, name: str) -> None:
        self.downgrade_calls.append(("drop_table", name, None))

    def drop_constraint(
        self,
        name: str,
        table_name: str,
        type_: str | None = None,
    ) -> None:
        self.downgrade_calls.append(("drop_constraint", name, table_name))

    def drop_column(self, table_name: str, name: str) -> None:
        self.downgrade_calls.append(("drop_column", name, table_name))


def _record_upgrade(migration: Any) -> _MigrationRecorder:
    recorder = _MigrationRecorder()
    previous_op = migration.op
    migration.op = recorder
    try:
        migration.upgrade()
    finally:
        migration.op = previous_op
    return recorder


def _record_downgrade(migration: Any) -> _MigrationRecorder:
    recorder = _MigrationRecorder()
    previous_op = migration.op
    migration.op = recorder
    try:
        migration.downgrade()
    finally:
        migration.op = previous_op
    return recorder


def test_member_additions_are_nullable_and_guarded_without_backfill():
    assert ALLOWED_COLUMN_ROLES == frozenset({
        COLUMN_ROLE_FOUNDATION,
        COLUMN_ROLE_STOREY,
        COLUMN_ROLE_TOP,
        COLUMN_ROLE_UNKNOWN,
    })

    columns = Member.__table__.columns
    assert MEMBER_COLUMN_NAMES <= set(columns.keys())
    for name in MEMBER_COLUMN_NAMES:
        assert columns[name].nullable is True
        assert columns[name].server_default is None

    assert columns["column_role"].type.length == 32
    assert columns["elevation_reference"].type.length == 64
    checks = _checks(Member.__table__)
    assert MEMBER_CONSTRAINT_NAMES <= set(checks)
    assert "foundation_column" in checks["ck_members_column_role"].lower()
    assert "top_elevation > bottom_elevation" in checks[
        "ck_members_column_elevation_bounds_ordered"
    ]


def test_import_session_model_contract():
    table = ImportSession.__table__
    expected_columns = {
        "id", "organization_id", "project_id", "floor_id", "drawing_id",
        "extraction_task_id", "commit_task_id", "created_by", "status", "mode",
        "page", "source_sha256", "rendered_sha256", "source_path", "owns_source",
        "input_fingerprint", "extraction_summary", "warnings",
        "building_dimensions", "tile_plan", "extraction_metadata", "version",
        "expires_at", "created_at", "updated_at",
    }
    assert set(table.columns.keys()) == expected_columns
    assert table.c.source_sha256.nullable is False
    assert table.c.source_path.nullable is True
    assert table.c.owns_source.nullable is False
    assert table.c.version.nullable is False
    assert table.c.created_at.type.timezone is True
    assert table.c.updated_at.type.timezone is True
    assert table.c.expires_at.type.timezone is True

    expected_fk_actions = {
        "organization_id": ("organizations.id", "CASCADE"),
        "project_id": ("projects.id", "CASCADE"),
        "floor_id": ("floors.id", "CASCADE"),
        "drawing_id": ("drawings.id", "SET NULL"),
        "extraction_task_id": ("background_tasks.id", "SET NULL"),
        "commit_task_id": ("background_tasks.id", "SET NULL"),
        "created_by": ("users.id", "RESTRICT"),
    }
    for column_name, (target, ondelete) in expected_fk_actions.items():
        fk = _foreign_key(table.c[column_name])
        assert fk.target_fullname == target
        assert fk.ondelete == ondelete

    checks = _checks(table)
    assert set(checks) >= {
        "ck_import_sessions_status",
        "ck_import_sessions_mode",
        "ck_import_sessions_page_positive",
        "ck_import_sessions_version_positive",
    }
    index_names = {index.name for index in table.indexes}
    assert index_names >= {
        "ix_import_sessions_organization_status",
        "ix_import_sessions_project_created_at",
        "ix_import_sessions_floor_status",
    }


def test_import_candidate_and_tile_checkpoint_model_contracts():
    candidate = ImportCandidate.__table__
    assert candidate.c.original_payload.nullable is False
    assert candidate.c.candidate_payload.nullable is False
    assert candidate.c.requires_review.nullable is False
    assert candidate.c.human_corrected.nullable is False
    assert _foreign_key(candidate.c.session_id).ondelete == "CASCADE"
    assert _foreign_key(candidate.c.reviewed_by).ondelete == "SET NULL"
    assert {constraint.name for constraint in candidate.constraints} >= {
        "uq_import_candidates_session_ordinal",
        "ck_import_candidates_column_role",
        "ck_import_candidates_elevation_bounds_paired",
        "ck_import_candidates_elevation_bounds_ordered",
        "ck_import_candidates_version_positive",
    }
    assert {index.name for index in candidate.indexes} >= {
        "ix_import_candidates_session_review",
    }

    checkpoint = ImportTileCheckpoint.__table__
    assert checkpoint.c.tile_metadata.nullable is False
    assert checkpoint.c.normalized_result.nullable is True
    assert checkpoint.c.result_sha256.nullable is True
    assert _foreign_key(checkpoint.c.session_id).ondelete == "CASCADE"
    assert {constraint.name for constraint in checkpoint.constraints} >= {
        "uq_import_tile_checkpoints_session_page_tile",
        "ck_import_tile_checkpoints_page_positive",
        "ck_import_tile_checkpoints_tile_id_nonnegative",
        "ck_import_tile_checkpoints_row_nonnegative",
        "ck_import_tile_checkpoints_col_nonnegative",
        "ck_import_tile_checkpoints_status",
        "ck_import_tile_checkpoints_attempt_count_nonnegative",
    }
    assert {index.name for index in checkpoint.indexes} >= {
        "ix_import_tile_checkpoints_session_status",
    }


def test_migration_matches_member_and_new_table_contracts():
    migration = _load_migration()
    assert migration.revision == "20260831_staged_import_sessions"
    assert migration.down_revision == "20260827_active_calculation_task"

    recorder = _record_upgrade(migration)
    assert {
        name for table_name, name in recorder.added_columns if table_name == "members"
    } == MEMBER_COLUMN_NAMES

    for name in MEMBER_COLUMN_NAMES:
        model_column = Member.__table__.c[name]
        migration_column = recorder.added_columns[("members", name)]
        assert migration_column.nullable == model_column.nullable
        assert type(migration_column.type) is type(model_column.type)
        assert getattr(migration_column.type, "length", None) == getattr(
            model_column.type,
            "length",
            None,
        )

    model_member_checks = _checks(Member.__table__)
    assert {
        name for table_name, name in recorder.added_checks if table_name == "members"
    } == MEMBER_CONSTRAINT_NAMES
    for name in MEMBER_CONSTRAINT_NAMES:
        assert _normalized_sql(recorder.added_checks[("members", name)]) == (
            _normalized_sql(model_member_checks[name])
        )

    model_tables = {
        "import_sessions": ImportSession.__table__,
        "import_candidates": ImportCandidate.__table__,
        "import_tile_checkpoints": ImportTileCheckpoint.__table__,
    }
    assert set(recorder.created_tables) == set(model_tables)
    for name, model_table in model_tables.items():
        migration_table = recorder.created_tables[name]
        assert set(migration_table.columns.keys()) == set(model_table.columns.keys())
        for column_name in model_table.columns.keys():
            model_column = model_table.c[column_name]
            migration_column = migration_table.c[column_name]
            assert migration_column.nullable == model_column.nullable
            assert type(migration_column.type) is type(model_column.type)
            assert getattr(migration_column.type, "length", None) == getattr(
                model_column.type,
                "length",
                None,
            )
            assert (migration_column.server_default is None) == (
                model_column.server_default is None
            )

        model_checks = _checks(model_table)
        migration_checks = _checks(migration_table)
        assert set(migration_checks) == set(model_checks)
        for constraint_name in model_checks:
            assert _normalized_sql(migration_checks[constraint_name]) == (
                _normalized_sql(model_checks[constraint_name])
            )
        assert _foreign_key_contracts(migration_table) == _foreign_key_contracts(
            model_table
        )
        assert _unique_contracts(migration_table) == _unique_contracts(model_table)


def test_migration_downgrade_removes_dependants_before_session_and_member_columns():
    migration = _load_migration()
    recorder = _record_downgrade(migration)

    table_drops = [
        name for action, name, _table in recorder.downgrade_calls
        if action == "drop_table"
    ]
    assert table_drops == [
        "import_tile_checkpoints",
        "import_candidates",
        "import_sessions",
    ]

    session_drop_position = recorder.downgrade_calls.index(
        ("drop_table", "import_sessions", None)
    )
    member_drop_positions = [
        index
        for index, (action, _name, table_name) in enumerate(recorder.downgrade_calls)
        if action in {"drop_constraint", "drop_column"} and table_name == "members"
    ]
    assert member_drop_positions
    assert all(position > session_drop_position for position in member_drop_positions)
