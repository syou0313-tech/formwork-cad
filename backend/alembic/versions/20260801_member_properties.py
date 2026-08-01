"""部材に properties（JSONB）を追加

2026-08-01 段階1-2 階段の段型枠:
階段の段数・蹴上・踏面は寸法3列（width/height/depth）に入らない部材固有の値で、
画面（StairSection.tsx）と AI 抽出（ai_vision_service STEP11）は既に
member.properties へ書き込む前提で作られていたが、保存先の列が存在せず
入力が捨てられていた（＝段型枠を計上できず階段が約41%過小になっていた）。

additive・可逆（down で drop）。nullable のため既存部材への影響なし
（既存部材は properties NULL ＝「部材固有の値は未入力」を正直に表す）。

Revision ID: 20260801_member_props
Revises: 20260731_bool_defaults_auth
Create Date: 2026-08-01
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "20260801_member_props"
down_revision = "20260731_bool_defaults_auth"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 部材型ごとに必要な項目が違うため列を増やさず JSONB で受ける。
    # 数量に効くキー（階段の step_count / riser / tread）は estimation_service が読む
    op.add_column("members", sa.Column("properties", JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("members", "properties")
