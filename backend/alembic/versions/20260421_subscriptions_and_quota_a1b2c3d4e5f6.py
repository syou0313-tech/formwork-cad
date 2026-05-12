"""subscriptions_and_quota

Revision ID: a1b2c3d4e5f6
Revises: dd6d6bd14ac5
Create Date: 2026-04-21 06:00:00.000000+00:00

課金プラン・利用量管理テーブルを追加。
- subscriptions: 組織ごとのプラン（free/starter/standard/enterprise）と制限値
- usage_logs: 月次API利用量の記録
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
import geoalchemy2  # noqa: F401  GeoAlchemy2 Geometry 型の自動 import (formwork-cad 専用カスタム)

revision: str = 'a1b2c3d4e5f6'
down_revision: Union[str, None] = 'dd6d6bd14ac5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ------------------------------------------------------------------ #
    # subscriptions テーブル
    # plan_type: free / starter / standard / enterprise
    # limits_json: {"projects": 3, "api_calls_per_month": 100, "storage_mb": 500}
    # ------------------------------------------------------------------ #
    op.create_table(
        'subscriptions',
        sa.Column('id', sa.UUID(), nullable=False, server_default=sa.text('gen_random_uuid()')),
        sa.Column('organization_id', sa.UUID(), nullable=False),
        sa.Column(
            'plan_type',
            sa.String(32),
            nullable=False,
            server_default='free',
            comment='free | starter | standard | enterprise',
        ),
        sa.Column(
            'limits_json',
            sa.JSON(),
            nullable=True,
            comment='{"projects": N, "api_calls_per_month": N, "storage_mb": N}',
        ),
        sa.Column(
            'status',
            sa.String(16),
            nullable=False,
            server_default='active',
            comment='active | suspended | cancelled',
        ),
        sa.Column('trial_ends_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            'created_at',
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text('NOW()'),
        ),
        sa.Column(
            'updated_at',
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text('NOW()'),
            onupdate=sa.text('NOW()'),
        ),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.UniqueConstraint('organization_id', name='uq_subscriptions_org'),
    )
    op.create_index('ix_subscriptions_organization_id', 'subscriptions', ['organization_id'])
    op.create_index('ix_subscriptions_plan_type', 'subscriptions', ['plan_type'])

    # ------------------------------------------------------------------ #
    # usage_logs テーブル
    # 月次ごとに 1 行（org × year_month の複合ユニーク制約）
    # ------------------------------------------------------------------ #
    op.create_table(
        'usage_logs',
        sa.Column('id', sa.UUID(), nullable=False, server_default=sa.text('gen_random_uuid()')),
        sa.Column('organization_id', sa.UUID(), nullable=False),
        sa.Column(
            'year_month',
            sa.String(7),
            nullable=False,
            comment='YYYY-MM 形式（例: 2026-04）',
        ),
        sa.Column('api_calls', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('storage_mb', sa.Numeric(10, 2), nullable=False, server_default='0'),
        sa.Column('calculation_runs', sa.Integer(), nullable=False, server_default='0'),
        sa.Column(
            'updated_at',
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text('NOW()'),
        ),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.UniqueConstraint('organization_id', 'year_month', name='uq_usage_logs_org_month'),
    )
    op.create_index('ix_usage_logs_organization_id', 'usage_logs', ['organization_id'])
    op.create_index('ix_usage_logs_year_month', 'usage_logs', ['year_month'])


def downgrade() -> None:
    op.drop_index('ix_usage_logs_year_month', table_name='usage_logs')
    op.drop_index('ix_usage_logs_organization_id', table_name='usage_logs')
    op.drop_table('usage_logs')

    op.drop_index('ix_subscriptions_plan_type', table_name='subscriptions')
    op.drop_index('ix_subscriptions_organization_id', table_name='subscriptions')
    op.drop_table('subscriptions')
