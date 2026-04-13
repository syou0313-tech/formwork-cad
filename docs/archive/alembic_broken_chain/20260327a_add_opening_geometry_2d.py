"""Add geometry_2d column to openings for 2D rendering

Revision ID: 20260327a
Revises: 20260326a
Create Date: 2026-03-27
"""
from alembic import op
import sqlalchemy as sa
from geoalchemy2 import Geometry

revision = '20260327a'
down_revision = '20260326a'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        'openings',
        sa.Column('geometry_2d', Geometry('POLYGON', srid=0), nullable=True)
    )
    # Backfill: extract 2D envelope from existing 3D geometry
    op.execute("""
        UPDATE openings
        SET geometry_2d = ST_Force2D(ST_Envelope(geometry))
        WHERE geometry IS NOT NULL AND geometry_2d IS NULL
    """)


def downgrade() -> None:
    op.drop_column('openings', 'geometry_2d')
