"""add openings table

Revision ID: 20260107_openings
Revises: 7df4b4ff27ad
Create Date: 2026-01-07

建築数量積算基準対応: 開口部テーブル追加
- 0.5m²ルール対応
- 小口相殺ロジック対応
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


# revision identifiers
revision = '20260107_openings'
down_revision = '7df4b4ff27ad'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'openings',
        sa.Column('id', UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text('gen_random_uuid()')),
        sa.Column('member_id', UUID(as_uuid=True),
                  sa.ForeignKey('members.id', ondelete='CASCADE'),
                  nullable=False),
        sa.Column('type', sa.String(10), nullable=False),
        sa.Column('name', sa.String(50), nullable=True),
        sa.Column('width', sa.Float, nullable=False),
        sa.Column('height', sa.Float, nullable=False),
        sa.Column('offset_x', sa.Float, nullable=False, server_default='0.0'),
        sa.Column('offset_z', sa.Float, nullable=False, server_default='0.0'),
        sa.Column('area', sa.Float, nullable=True),
        sa.Column('is_deducted', sa.Boolean, nullable=False,
                  server_default=sa.text('false')),
        sa.Column('created_at', sa.DateTime, server_default=sa.func.now()),
    )

    # Index for fast lookup by member
    op.create_index('idx_openings_member_id', 'openings', ['member_id'])


def downgrade() -> None:
    op.drop_index('idx_openings_member_id', table_name='openings')
    op.drop_table('openings')
