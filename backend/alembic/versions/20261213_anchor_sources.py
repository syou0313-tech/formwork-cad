"""建物寸法線に伏図の階と出所を記録する。旧行はどちらも NULL。

旧版へ戻す際は書き込みを止め、移行ファイルがある状態で downgrade する。
新しい出所情報を失うため、事前の退避を保持しておく。
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20261213_anchor_sources"
down_revision = "20261129_confirmations"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("anchors", sa.Column("floor_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("anchors", sa.Column("source_key", sa.String(64), nullable=True))
    op.add_column("anchors", sa.Column("is_partial", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_foreign_key("fk_anchors_floor", "anchors", "floors", ["floor_id"], ["id"], ondelete="CASCADE")
    op.create_unique_constraint("uq_anchors_source", "anchors", ["project_id", "floor_id", "source_key", "type"])


def downgrade():
    op.drop_constraint("uq_anchors_source", "anchors", type_="unique")
    op.drop_constraint("fk_anchors_floor", "anchors", type_="foreignkey")
    op.drop_column("anchors", "is_partial")
    op.drop_column("anchors", "source_key")
    op.drop_column("anchors", "floor_id")
