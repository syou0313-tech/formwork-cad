"""段階AI取込のセッション・候補・タイル再開点を追加する

既存部材は柱の用途・上下端を確定できないため、membersの新列は全てNULLのまま
追加する。既存取込の挙動もこのmigrationでは変更しない。

Revision ID: 20260831_staged_import_sessions
Revises: 20260827_active_calculation_task
Create Date: 2026-08-31
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

from alembic import op

revision = "20260831_staged_import_sessions"
down_revision = "20260827_active_calculation_task"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "members",
        sa.Column("column_role", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "members",
        sa.Column("bottom_elevation", sa.Float(), nullable=True),
    )
    op.add_column(
        "members",
        sa.Column("top_elevation", sa.Float(), nullable=True),
    )
    op.add_column(
        "members",
        sa.Column("elevation_reference", sa.String(length=64), nullable=True),
    )
    op.create_check_constraint(
        "ck_members_column_role",
        "members",
        "column_role IS NULL OR column_role IN "
        "('FOUNDATION_COLUMN', 'STOREY_COLUMN', 'TOP_COLUMN', 'UNKNOWN')",
    )
    op.create_check_constraint(
        "ck_members_column_elevation_bounds_paired",
        "members",
        "(bottom_elevation IS NULL AND top_elevation IS NULL) OR "
        "(bottom_elevation IS NOT NULL AND top_elevation IS NOT NULL)",
    )
    op.create_check_constraint(
        "ck_members_column_elevation_bounds_ordered",
        "members",
        "bottom_elevation IS NULL OR top_elevation > bottom_elevation",
    )

    op.create_table(
        "import_sessions",
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("organization_id", UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", UUID(as_uuid=True), nullable=False),
        sa.Column("floor_id", UUID(as_uuid=True), nullable=False),
        sa.Column("drawing_id", UUID(as_uuid=True), nullable=True),
        sa.Column("extraction_task_id", UUID(as_uuid=True), nullable=True),
        sa.Column("commit_task_id", UUID(as_uuid=True), nullable=True),
        sa.Column("created_by", UUID(as_uuid=True), nullable=False),
        sa.Column(
            "status",
            sa.String(length=32),
            nullable=False,
            server_default=sa.text("'PENDING'"),
        ),
        sa.Column(
            "mode",
            sa.String(length=16),
            nullable=False,
            server_default=sa.text("'replace'"),
        ),
        sa.Column("page", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("source_sha256", sa.String(length=64), nullable=False),
        sa.Column("rendered_sha256", sa.String(length=64), nullable=True),
        sa.Column("source_path", sa.Text(), nullable=True),
        sa.Column(
            "owns_source",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("input_fingerprint", sa.String(length=64), nullable=True),
        sa.Column("extraction_summary", JSONB(), nullable=True),
        sa.Column("warnings", JSONB(), nullable=True),
        sa.Column("building_dimensions", JSONB(), nullable=True),
        sa.Column("tile_plan", JSONB(), nullable=True),
        sa.Column("extraction_metadata", JSONB(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name="fk_import_sessions_organization_id_organizations",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name="fk_import_sessions_project_id_projects",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["floor_id"],
            ["floors.id"],
            name="fk_import_sessions_floor_id_floors",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["drawing_id"],
            ["drawings.id"],
            name="fk_import_sessions_drawing_id_drawings",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["extraction_task_id"],
            ["background_tasks.id"],
            name="fk_import_sessions_extraction_task_id_background_tasks",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["commit_task_id"],
            ["background_tasks.id"],
            name="fk_import_sessions_commit_task_id_background_tasks",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name="fk_import_sessions_created_by_users",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'EXTRACTING', 'INCOMPLETE', 'REVIEW_READY', "
            "'READY', 'COMMITTING', 'APPLIED', 'FAILED', 'CANCELLED', 'EXPIRED')",
            name="ck_import_sessions_status",
        ),
        sa.CheckConstraint(
            "mode IN ('replace', 'append')",
            name="ck_import_sessions_mode",
        ),
        sa.CheckConstraint("page > 0", name="ck_import_sessions_page_positive"),
        sa.CheckConstraint("version > 0", name="ck_import_sessions_version_positive"),
    )
    op.create_index(
        "ix_import_sessions_organization_status",
        "import_sessions",
        ["organization_id", "status"],
    )
    op.create_index(
        "ix_import_sessions_project_created_at",
        "import_sessions",
        ["project_id", "created_at"],
    )
    op.create_index(
        "ix_import_sessions_floor_status",
        "import_sessions",
        ["floor_id", "status"],
    )

    op.create_table(
        "import_candidates",
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("session_id", UUID(as_uuid=True), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("member_type", sa.String(length=16), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("original_payload", JSONB(), nullable=False),
        sa.Column("candidate_payload", JSONB(), nullable=False),
        sa.Column("column_role", sa.String(length=32), nullable=True),
        sa.Column("bottom_elevation", sa.Float(), nullable=True),
        sa.Column("top_elevation", sa.Float(), nullable=True),
        sa.Column("height", sa.Float(), nullable=True),
        sa.Column("pos_z", sa.Float(), nullable=True),
        sa.Column("elevation_reference", sa.String(length=64), nullable=True),
        sa.Column(
            "requires_review",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "review_reasons",
            JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "human_corrected",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("reviewed_by", UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["import_sessions.id"],
            name="fk_import_candidates_session_id_import_sessions",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["reviewed_by"],
            ["users.id"],
            name="fk_import_candidates_reviewed_by_users",
            ondelete="SET NULL",
        ),
        sa.UniqueConstraint(
            "session_id",
            "ordinal",
            name="uq_import_candidates_session_ordinal",
        ),
        sa.CheckConstraint(
            "column_role IS NULL OR column_role IN "
            "('FOUNDATION_COLUMN', 'STOREY_COLUMN', 'TOP_COLUMN', 'UNKNOWN')",
            name="ck_import_candidates_column_role",
        ),
        sa.CheckConstraint(
            "(bottom_elevation IS NULL AND top_elevation IS NULL) OR "
            "(bottom_elevation IS NOT NULL AND top_elevation IS NOT NULL)",
            name="ck_import_candidates_elevation_bounds_paired",
        ),
        sa.CheckConstraint(
            "bottom_elevation IS NULL OR top_elevation > bottom_elevation",
            name="ck_import_candidates_elevation_bounds_ordered",
        ),
        sa.CheckConstraint("version > 0", name="ck_import_candidates_version_positive"),
    )
    op.create_index(
        "ix_import_candidates_session_review",
        "import_candidates",
        ["session_id", "requires_review"],
    )

    op.create_table(
        "import_tile_checkpoints",
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("session_id", UUID(as_uuid=True), nullable=False),
        sa.Column("page", sa.Integer(), nullable=False),
        sa.Column("tile_id", sa.Integer(), nullable=False),
        sa.Column("row", sa.Integer(), nullable=False),
        sa.Column("col", sa.Integer(), nullable=False),
        sa.Column("tile_metadata", JSONB(), nullable=False),
        sa.Column("normalized_result", JSONB(), nullable=True),
        sa.Column("result_sha256", sa.String(length=64), nullable=True),
        sa.Column(
            "status",
            sa.String(length=16),
            nullable=False,
            server_default=sa.text("'PENDING'"),
        ),
        sa.Column(
            "attempt_count",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("error_code", sa.String(length=100), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["import_sessions.id"],
            name="fk_import_tile_checkpoints_session_id_import_sessions",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "session_id",
            "page",
            "tile_id",
            name="uq_import_tile_checkpoints_session_page_tile",
        ),
        sa.CheckConstraint(
            "page > 0",
            name="ck_import_tile_checkpoints_page_positive",
        ),
        sa.CheckConstraint(
            "tile_id >= 0",
            name="ck_import_tile_checkpoints_tile_id_nonnegative",
        ),
        sa.CheckConstraint(
            "row >= 0",
            name="ck_import_tile_checkpoints_row_nonnegative",
        ),
        sa.CheckConstraint(
            "col >= 0",
            name="ck_import_tile_checkpoints_col_nonnegative",
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'COMPLETED', 'FAILED')",
            name="ck_import_tile_checkpoints_status",
        ),
        sa.CheckConstraint(
            "attempt_count >= 0",
            name="ck_import_tile_checkpoints_attempt_count_nonnegative",
        ),
    )
    op.create_index(
        "ix_import_tile_checkpoints_session_status",
        "import_tile_checkpoints",
        ["session_id", "status"],
    )


def downgrade() -> None:
    # 子テーブルから落とし、参照先を先に消さない。
    op.drop_table("import_tile_checkpoints")
    op.drop_table("import_candidates")
    op.drop_table("import_sessions")

    op.drop_constraint(
        "ck_members_column_elevation_bounds_ordered",
        "members",
        type_="check",
    )
    op.drop_constraint(
        "ck_members_column_elevation_bounds_paired",
        "members",
        type_="check",
    )
    op.drop_constraint("ck_members_column_role", "members", type_="check")
    op.drop_column("members", "elevation_reference")
    op.drop_column("members", "top_elevation")
    op.drop_column("members", "bottom_elevation")
    op.drop_column("members", "column_role")
