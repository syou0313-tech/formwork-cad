"""Structure Integrity Phase 5

Revision ID: 20260112_integrity
Revises: 57b7e5be250a
Create Date: 2026-01-12

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

# revision identifiers
revision = '20260112_integrity'
down_revision = '57b7e5be250a'
branch_labels = None
depends_on = None

def upgrade() -> None:
    # 1. Add new columns
    op.add_column('members', sa.Column('grid_id_x', UUID(as_uuid=True), nullable=True))
    op.add_column('members', sa.Column('grid_id_y', UUID(as_uuid=True), nullable=True))
    op.add_column('members', sa.Column('integrity_status', sa.String(20), nullable=False, server_default='VALID'))
    op.add_column('members', sa.Column('integrity_message', sa.String(255), nullable=True))
    
    # 2. Add FKs
    op.create_foreign_key('fk_members_grid_id_x', 'members', 'grids', ['grid_id_x'], ['id'])
    op.create_foreign_key('fk_members_grid_id_y', 'members', 'grids', ['grid_id_y'], ['id'])
    
    # 3. Drop old grid_id
    # Use raw SQL to handle "IF EXISTS" safely without aborting transaction
    op.execute(sa.text("ALTER TABLE members DROP CONSTRAINT IF EXISTS members_grid_id_fkey"))
    op.execute(sa.text("ALTER TABLE members DROP COLUMN IF EXISTS grid_id"))


def downgrade() -> None:
    # Reverse
    op.add_column('members', sa.Column('grid_id', UUID(as_uuid=True), nullable=True))
    op.create_foreign_key('members_grid_id_fkey', 'members', 'grids', ['grid_id'], ['id'])
    
    op.drop_constraint('fk_members_grid_id_y', 'members', type_='foreignkey')
    op.drop_constraint('fk_members_grid_id_x', 'members', type_='foreignkey')
    
    op.drop_column('members', 'integrity_message')
    op.drop_column('members', 'integrity_status')
    op.drop_column('members', 'grid_id_y')
    op.drop_column('members', 'grid_id_x')
