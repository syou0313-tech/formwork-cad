"""members の boolean 列に server_default false + 既存 NULL バックフィル

NULL の is_locked が MemberResponse(bool) の検証で 500 を起こし、
プロジェクトが開けなくなる実障害が発生した（2026-06-11 実機監査）。
アプリ層のガード（or False）に加え、DB 層でも NULL を発生させない。

Revision ID: 20260611_bool_defaults
Revises: 20260513_formwork
Create Date: 2026-06-11
"""
from alembic import op
import sqlalchemy as sa

revision = "20260611_bool_defaults"
down_revision = "20260513_formwork"
branch_labels = None
depends_on = None

BOOL_COLUMNS = (
    "is_confirmed", "is_locked", "is_deleted", "is_snapped",
    "is_anchor", "needs_review",
)


def upgrade() -> None:
    for col in BOOL_COLUMNS:
        op.execute(f"UPDATE members SET {col} = false WHERE {col} IS NULL")
        op.alter_column(
            "members", col,
            server_default=sa.text("false"),
            existing_type=sa.Boolean(),
        )


def downgrade() -> None:
    # server_default の除去のみ（バックフィルした値は安全のため戻さない）
    for col in BOOL_COLUMNS:
        op.alter_column(
            "members", col,
            server_default=None,
            existing_type=sa.Boolean(),
        )
