"""members の 3D 幾何列に ND GIST インデックス追加

2026-07-28 フェーズ0-6: 空間計算パイプラインの &&&（n次元バウンディングボックス）
フィルタが対象インデックス不在で全件 seq scan になっていた。
UACJ 実案件（1000部材級）へのスケール前提条件。
additive・可逆（down で drop）。既存データへの影響なし。

Revision ID: 20260728_nd_gist
Revises: 20260612_org_settings
Create Date: 2026-07-28
"""
from alembic import op

revision = "20260728_nd_gist"
down_revision = "20260612_org_settings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # &&& は gist_geometry_ops_nd（n次元演算子クラス）のインデックスのみ使用する。
    # 既定の 2D GIST では 3D バウンディングボックス検索を加速できない
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_members_solid_geometry_nd "
        "ON members USING gist (solid_geometry gist_geometry_ops_nd)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_members_net_geometry_nd "
        "ON members USING gist (net_geometry gist_geometry_ops_nd)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_members_net_geometry_nd")
    op.execute("DROP INDEX IF EXISTS ix_members_solid_geometry_nd")
