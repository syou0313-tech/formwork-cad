"""図面ファイル保管テーブル追加

2026-07-28 フェーズ1-3: 大容量PDF（UACJ 129MB/202頁級）を一度アップロードして保管し、
取込・寸法表読取・ページプレビューが再送なしで参照できるようにする台帳。
additive・可逆（down で drop）。既存データへの影響なし。

Revision ID: 20260728_drawings
Revises: 20260728_member_schedules
Create Date: 2026-07-28
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

revision = "20260728_drawings"
down_revision = "20260728_member_schedules"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "drawings",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("project_id", UUID(as_uuid=True),
                  sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("mime", sa.String(64), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("page_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("path", sa.String(512), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("now()")),
    )
    op.create_index("ix_drawings_project_id", "drawings", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_drawings_project_id", table_name="drawings")
    op.drop_table("drawings")
