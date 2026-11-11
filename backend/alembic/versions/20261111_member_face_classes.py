"""部材の面ごとの型枠の区分（members.side_class / members.bottom_class）

2026-11-11 計画 docs/plans/2026-11-11-real-reading-plan.md 追記 2 の確認 3-1（翔さん承認）。

実務の内訳は、同じ部材でも面で区分が分かれる（床板の底面はデッキや断熱兼用型枠、端の側面は在来の型枠）。
それまでは部材ごとに「普通／打放」の 1 つだけで、部材の面積は丸ごと 1 行に入っていた。

  side_class   … 側面の区分（案件の区分の一覧のコード）。NULL＝今までどおり（formwork_type の値）
  bottom_class … 底面の区分。NULL＝側面と同じ

どちらも空が既定で、空の時は今と同じ数え方になる。面積の計算は変えない（区分は、採用済みの面積を
どの行へ入れるかだけを決める）。既存の列（formwork_type・location_type）と値は変えない。

additive のみ（既存行は NULL＝従来動作のまま・数量への影響なし）。戻す時は 2 列を落とすだけ。
"""
from alembic import op
import sqlalchemy as sa

revision = "20261111_member_face_classes"
down_revision = "20261110_local_trial_workflow"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("members", sa.Column("side_class", sa.String(length=32), nullable=True))
    op.add_column("members", sa.Column("bottom_class", sa.String(length=32), nullable=True))


def downgrade() -> None:
    op.drop_column("members", "bottom_class")
    op.drop_column("members", "side_class")
