"""耐圧盤・土間の底面型枠ポリシー列（members.bottom_face_policy）

2026-08-06 実案件（エースベーカリー春日井）投入で、耐圧盤（SLB で投入した
排水処理槽の底盤）の底面約165㎡が採用値に混入した。実務は捨てコン直打ちで
底面型枠を組まないのが通例だが、B式（幾何）にその知識がない。

基準そのもの（どの板を「不要」とするか）は檀社長未決のためソフトに固定しない。
「この板は底面型枠不要」を人が部材ごとに選べる印だけを持つ。

  'exclude' … 底面の型枠を計上しない（捨てコン直打ち・人間の判断）
  NULL     … 自動＝従来どおり計上する（既定。選ぶまで数字を動かさない）

additive のみ（既存行は NULL＝従来動作のまま・既定では数量への影響なし）。
"""
from alembic import op
import sqlalchemy as sa

revision = "20260806_bottom_face_policy"
down_revision = "20260806_review_source"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "members",
        sa.Column("bottom_face_policy", sa.String(length=10), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("members", "bottom_face_policy")
