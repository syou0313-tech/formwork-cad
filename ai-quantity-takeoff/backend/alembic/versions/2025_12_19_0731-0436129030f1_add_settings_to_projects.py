"""add settings to projects

Revision ID: 0436129030f1
Revises: add_net_geometry_001
Create Date: 2025-12-19 07:31:55.138904+09:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
import geoalchemy2  # 空間型のインポートを強制


# revision identifiers, used by Alembic.
revision: str = '0436129030f1'
down_revision: Union[str, None] = 'add_net_geometry_001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('projects', sa.Column('settings', postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default='{}'))


def downgrade() -> None:
    op.drop_column('projects', 'settings')
