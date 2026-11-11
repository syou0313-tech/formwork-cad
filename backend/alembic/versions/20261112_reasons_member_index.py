"""計算根拠の表を部材で引く索引（calculation_reasons.member_id）

2026-11-12 計画 docs/plans/2026-11-11-real-reading-plan.md 追記 3 の確認 B（翔さん承認）。

計算根拠の表には主キーの索引しか無く、部材ごとに「最新の根拠 1 件」を引く問い合わせ
（calculation_service・calculation_scope_review の LEFT JOIN LATERAL）が、部材 1 件ごとに表を全部読んでいた。
実務の規模（2,093 部材・計算根拠 27,046 行）で、積算の読み出し 27.1 秒・内訳の行 27.6 秒・積算の前の点検 53.1 秒。
画面を開くと読み出しが同時に走り、60 秒の上限で 503 になった。この索引で 1.9 秒・3.0 秒・3.7 秒になる
（実測の記録 docs/verification/2026-11-11-real-reading/slow-read-measurement.json）。

値は何も変えない（索引を足すだけ）。戻す時は索引を落とすだけ。
版の名前は 32 文字まで（alembic_version.version_num の幅）。
"""
from alembic import op

revision = "20261112_reasons_member_index"
down_revision = "20261111_member_face_classes"
branch_labels = None
depends_on = None

# モデル（src/db/models.py の CalculationReason）と同じ名前・同じ列
INDEX_NAME = "ix_calculation_reasons_member_id"


def upgrade() -> None:
    op.create_index(INDEX_NAME, "calculation_reasons", ["member_id"])


def downgrade() -> None:
    op.drop_index(INDEX_NAME, table_name="calculation_reasons")
