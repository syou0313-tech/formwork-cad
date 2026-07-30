"""図面に頁役割分類（page_roles）を追加

2026-07-31 import-trust WS-E（複数ページ一括取込）:
AIによる頁役割判定（伏図/符号表/立面・断面/詳細/表紙/その他）の結果を
図面台帳に保存し、一括取込ウィザードの初期値として再利用する。
分類は既定値であって固定でない（人間の修正が常に勝つ）。

additive・可逆（down で drop）。nullable のため既存図面への影響なし。

Revision ID: 20260731_drawing_page_roles
Revises: 20260730_member_source
Create Date: 2026-07-31
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "20260731_drawing_page_roles"
down_revision = "20260730_member_source"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # [{"page": 1, "role": "FLOOR_PLAN", "title": "2階床伏図",
    #   "floor_label": "2F", "confidence": 0.9}, ...]
    op.add_column("drawings", sa.Column("page_roles", JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("drawings", "page_roles")
