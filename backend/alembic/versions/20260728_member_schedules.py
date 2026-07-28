"""部材符号表（断面リスト読み取り結果）テーブル追加

2026-07-28 フェーズ1-2: AI 2段階読み取りの第1段（断面リスト頁→符号×寸法表）の保存先。
伏図取込時に符号（C1/G1等）で引当てて断面寸法を確定する。
additive・可逆（down で drop）。既存データへの影響なし。

Revision ID: 20260728_member_schedules
Revises: 20260728_nd_gist
Create Date: 2026-07-28
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

revision = "20260728_member_schedules"
down_revision = "20260728_nd_gist"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "member_schedules",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("project_id", UUID(as_uuid=True),
                  sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("symbol", sa.String(32), nullable=False),
        sa.Column("member_type", sa.String(10), nullable=False),
        sa.Column("width", sa.Float(), nullable=True),
        sa.Column("depth", sa.Float(), nullable=True),
        sa.Column("height", sa.Float(), nullable=True),
        sa.Column("remarks", sa.String(255), nullable=True),
        sa.Column("source_page", sa.Integer(), nullable=True),
        sa.Column("confidence", sa.Float(), server_default="1.0"),
        sa.Column("is_manual", sa.Boolean(), server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.text("now()")),
    )
    op.create_index("ix_member_schedules_project_id", "member_schedules", ["project_id"])
    op.create_index("uq_member_schedules_project_symbol", "member_schedules",
                    ["project_id", "symbol"], unique=True)


def downgrade() -> None:
    op.drop_index("uq_member_schedules_project_symbol", table_name="member_schedules")
    op.drop_index("ix_member_schedules_project_id", table_name="member_schedules")
    op.drop_table("member_schedules")
