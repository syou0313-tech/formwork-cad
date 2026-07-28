"""単価マスタテーブル追加

2026-07-28 フェーズ1-5: 内訳書の単価列を自動で埋める組織別マスタ。
再出力のたびに手入力単価が消える問題の根治。
additive・可逆（down で drop）。既存データへの影響なし。

Revision ID: 20260728_unit_prices
Revises: 20260728_drawings
Create Date: 2026-07-28
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

revision = "20260728_unit_prices"
down_revision = "20260728_drawings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "unit_prices",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("organization_id", UUID(as_uuid=True),
                  sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("item_key", sa.String(64), nullable=False),
        sa.Column("label", sa.String(64), nullable=False),
        sa.Column("unit", sa.String(16), nullable=False, server_default="m²"),
        sa.Column("price", sa.Float(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.text("now()")),
    )
    op.create_index("uq_unit_prices_org_key", "unit_prices",
                    ["organization_id", "item_key"], unique=True)


def downgrade() -> None:
    op.drop_index("uq_unit_prices_org_key", table_name="unit_prices")
    op.drop_table("unit_prices")
