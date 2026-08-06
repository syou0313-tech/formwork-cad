"""人が立てた要レビューの出所列（members.review_source）

2026-08-06 実案件（エースベーカリー春日井）投入で、手動投入部材に立てた
needs_review / review_reason が積算実行のたびに FALSE/NULL へ戻る事象を実測した。

原因: フラグの生存条件が SCHEDULE_GAP_PREDICATE（取込由来）だけで、
「人が立てた」という出所情報が DB に存在せず、守りようがなかった。

対応: review_source VARCHAR(10) NULL を追加する。
  'human' … 人が立てた要レビュー（積算は消さない・spatial_queries.HUMAN_REVIEW_PREDICATE）
  NULL   … システム由来（従来どおり積算が管理する）

additive のみ（既存行は NULL＝従来動作のまま・数量への影響なし）。
"""
from alembic import op
import sqlalchemy as sa

revision = "20260806_review_source"
down_revision = "20260804_invite_hardening"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "members",
        sa.Column("review_source", sa.String(length=10), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("members", "review_source")
