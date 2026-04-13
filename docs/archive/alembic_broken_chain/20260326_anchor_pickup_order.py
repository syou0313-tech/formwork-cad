"""Add pickup_order to members for anchor-based coordinate system

Revision ID: 20260326a
Revises: dc967a9168da
Create Date: 2026-03-26
"""
from alembic import op
import sqlalchemy as sa

revision = '20260326a'
down_revision = 'dc967a9168da'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('members', sa.Column('pickup_order', sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column('members', 'pickup_order')
