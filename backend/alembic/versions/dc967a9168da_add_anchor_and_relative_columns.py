"""add_anchor_and_relative_columns

Revision ID: dc967a9168da
Revises: beefe0925c25
Create Date: 2026-01-25 22:12:46.594798

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op



# revision identifiers, used by Alembic.
revision: str = 'dc967a9168da'
down_revision: Union[str, Sequence[str], None] = 'beefe0925c25'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('members', sa.Column('is_anchor', sa.Boolean(), server_default='false', nullable=True))
    op.add_column('members', sa.Column('relative_x', sa.Float(), nullable=True))
    op.add_column('members', sa.Column('relative_y', sa.Float(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('members', 'relative_y')
    op.drop_column('members', 'relative_x')
    op.drop_column('members', 'is_anchor')
