"""organization_settings テーブル追加（組織別の暗号化設定・Gemini APIキー保管用）

2026-06-12: 管理画面から組織ごとに Gemini APIキーを登録できるようにする。
平文は保存せず Fernet 暗号化済みの値のみを置く（feedback_api_key_management）。
additive・可逆（down で drop）。既存データへの影響なし。

Revision ID: 20260612_org_settings
Revises: 20260611_bool_defaults
Create Date: 2026-06-12
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

revision = "20260612_org_settings"
down_revision = "20260611_bool_defaults"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "organization_settings",
        sa.Column("organization_id", UUID(as_uuid=True),
                  sa.ForeignKey("organizations.id", ondelete="CASCADE"),
                  primary_key=True, nullable=False),
        sa.Column("key", sa.String(64), primary_key=True, nullable=False),
        sa.Column("value_encrypted", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.text("now()")),
        sa.Column("updated_by", UUID(as_uuid=True),
                  sa.ForeignKey("users.id"), nullable=True),
    )
    op.create_index(
        "ix_organization_settings_org", "organization_settings", ["organization_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_organization_settings_org", table_name="organization_settings")
    op.drop_table("organization_settings")
