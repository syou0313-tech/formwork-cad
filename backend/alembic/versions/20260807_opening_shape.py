"""開口の形状（円形）対応列（openings.shape / openings.diameter）

2026-08-06 実案件（エースベーカリー春日井）で、蓋スラブの円形開口・マンホール群が
未控除だった。矩形（width×height）しか表現できず、円形開口を入れる手段がない。

  shape    … 'rect' | 'circle'。NULL は従来どおり矩形扱い（既存行は全て NULL）
  diameter … 円形のときの直径 m（circle 以外は NULL）

控除面積は既存 openings.area 列を SSoT にする（circle は π/4·d² をサーバが計算して
保存・rect は NULL のまま＝計算式は COALESCE(area, width*height) で従来値と不変）。

additive のみ（既存行は NULL＝従来動作のまま・数量への影響なし）。
"""
from alembic import op
import sqlalchemy as sa

revision = "20260807_opening_shape"
down_revision = "20260806_org_audit_logs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "openings",
        sa.Column("shape", sa.String(length=10), nullable=True),
    )
    op.add_column(
        "openings",
        sa.Column("diameter", sa.Float(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("openings", "diameter")
    op.drop_column("openings", "shape")
