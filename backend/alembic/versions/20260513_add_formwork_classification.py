"""add formwork_type and location_type to members

Revision ID: 20260513_formwork
Revises: a1b2c3d4e5f6
Create Date: 2026-05-13 00:00:00

檀社長社内フォーマット対応のため、Member に「型枠仕上げ種別（普通/打放）」と
「部位種別（基礎部/地上部/設備基礎）」の 2 フィールドを追加する。

既存部材には server_default で NORMAL / ABOVE_GROUND が自動的に入るため、
既存計算結果は変わらない。

ロールバック手順:
  alembic downgrade -1
  → カラムと Enum 型を削除。既存部材データは保持される。
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "20260513_formwork"
down_revision = "a1b2c3d4e5f6"  # 20260421_subscriptions_and_quota
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Enum 型の作成
    formwork_type_enum = sa.Enum(
        "NORMAL", "EXPOSED",
        name="formworktype",
    )
    formwork_type_enum.create(op.get_bind(), checkfirst=True)

    location_type_enum = sa.Enum(
        "FOUNDATION", "ABOVE_GROUND", "EQUIPMENT_FOUNDATION",
        name="locationtype",
    )
    location_type_enum.create(op.get_bind(), checkfirst=True)

    # カラム追加（既存部材には server_default が適用される）
    op.add_column(
        "members",
        sa.Column(
            "formwork_type",
            sa.Enum("NORMAL", "EXPOSED", name="formworktype", create_type=False),
            server_default="NORMAL",
            nullable=False,
        ),
    )
    op.add_column(
        "members",
        sa.Column(
            "location_type",
            sa.Enum("FOUNDATION", "ABOVE_GROUND", "EQUIPMENT_FOUNDATION", name="locationtype", create_type=False),
            server_default="ABOVE_GROUND",
            nullable=False,
        ),
    )


def downgrade() -> None:
    # カラム削除
    op.drop_column("members", "location_type")
    op.drop_column("members", "formwork_type")

    # Enum 型削除（他で参照されていない前提）
    op.execute("DROP TYPE IF EXISTS locationtype")
    op.execute("DROP TYPE IF EXISTS formworktype")
