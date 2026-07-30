"""部材に図面出所（drawing/page/bbox/AI読取値）を追加

2026-07-30 フェーズ3-3 視覚トレーサビリティ:
「この数量はどの図面の何頁のどこから読んだ値か」を部材に保持し、
内訳書の数字を図面上で目視検算できるようにする。

additive・可逆（down で drop）。全カラム nullable のため既存部材への影響なし
（既存部材は出所 NULL ＝「辿れない」を正直に表す）。
図面削除時は ondelete=SET NULL で部材は残し出所だけ失う。

Revision ID: 20260730_member_source
Revises: 20260728_unit_prices
Create Date: 2026-07-30
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "20260730_member_source"
down_revision = "20260728_unit_prices"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("members", sa.Column("source_drawing_id", UUID(as_uuid=True), nullable=True))
    op.add_column("members", sa.Column("source_page", sa.Integer(), nullable=True))
    op.add_column("members", sa.Column("source_bbox", JSONB(), nullable=True))
    op.add_column("members", sa.Column("ai_extracted", JSONB(), nullable=True))
    op.create_foreign_key(
        "fk_members_source_drawing_id", "members", "drawings",
        ["source_drawing_id"], ["id"], ondelete="SET NULL",
    )
    # 「この図面のこの頁から取り込んだ部材」の逆引き（照合パネル・再取込の対象特定）
    op.create_index("ix_members_source_drawing", "members",
                    ["source_drawing_id", "source_page"])


def downgrade() -> None:
    op.drop_index("ix_members_source_drawing", table_name="members")
    op.drop_constraint("fk_members_source_drawing_id", "members", type_="foreignkey")
    op.drop_column("members", "ai_extracted")
    op.drop_column("members", "source_bbox")
    op.drop_column("members", "source_page")
    op.drop_column("members", "source_drawing_id")
