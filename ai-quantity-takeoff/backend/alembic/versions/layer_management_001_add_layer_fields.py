"""Add layer management fields to spatial tables

Revision ID: layer_management_001
Revises: 0436129030f1
Create Date: 2025-12-20 13:48:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = 'layer_management_001'
down_revision = '0436129030f1'
branch_labels = None
depends_on = None


def upgrade():
    # Add layer management fields to spatial_columns
    op.add_column('spatial_columns', sa.Column('layer', sa.String(), nullable=False, server_default='L2_CONFIRMED'))
    op.add_column('spatial_columns', sa.Column('status', sa.String(), nullable=False, server_default='confirmed'))
    op.add_column('spatial_columns', sa.Column('confidence', sa.Float(), nullable=True))
    op.add_column('spatial_columns', sa.Column('edited_by_user', sa.Boolean(), nullable=False, server_default='false'))
    op.add_column('spatial_columns', sa.Column('original_ai_data', postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    
    # Create indexes
    op.create_index(op.f('ix_spatial_columns_layer'), 'spatial_columns', ['layer'], unique=False)
    op.create_index(op.f('ix_spatial_columns_status'), 'spatial_columns', ['status'], unique=False)
    
    # Add layer management fields to spatial_beams
    op.add_column('spatial_beams', sa.Column('layer', sa.String(), nullable=False, server_default='L2_CONFIRMED'))
    op.add_column('spatial_beams', sa.Column('status', sa.String(), nullable=False, server_default='confirmed'))
    op.add_column('spatial_beams', sa.Column('confidence', sa.Float(), nullable=True))
    op.add_column('spatial_beams', sa.Column('edited_by_user', sa.Boolean(), nullable=False, server_default='false'))
    op.add_column('spatial_beams', sa.Column('original_ai_data', postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    
    # Create indexes
    op.create_index(op.f('ix_spatial_beams_layer'), 'spatial_beams', ['layer'], unique=False)
    op.create_index(op.f('ix_spatial_beams_status'), 'spatial_beams', ['status'], unique=False)
    
    # Add layer management fields to spatial_walls
    op.add_column('spatial_walls', sa.Column('layer', sa.String(), nullable=False, server_default='L2_CONFIRMED'))
    op.add_column('spatial_walls', sa.Column('status', sa.String(), nullable=False, server_default='confirmed'))
    op.add_column('spatial_walls', sa.Column('confidence', sa.Float(), nullable=True))
    op.add_column('spatial_walls', sa.Column('edited_by_user', sa.Boolean(), nullable=False, server_default='false'))
    op.add_column('spatial_walls', sa.Column('original_ai_data', postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    
    # Create indexes
    op.create_index(op.f('ix_spatial_walls_layer'), 'spatial_walls', ['layer'], unique=False)
    op.create_index(op.f('ix_spatial_walls_status'), 'spatial_walls', ['status'], unique=False)
    
    # Add layer management fields to spatial_slabs
    op.add_column('spatial_slabs', sa.Column('layer', sa.String(), nullable=False, server_default='L2_CONFIRMED'))
    op.add_column('spatial_slabs', sa.Column('status', sa.String(), nullable=False, server_default='confirmed'))
    op.add_column('spatial_slabs', sa.Column('confidence', sa.Float(), nullable=True))
    op.add_column('spatial_slabs', sa.Column('edited_by_user', sa.Boolean(), nullable=False, server_default='false'))
    op.add_column('spatial_slabs', sa.Column('original_ai_data', postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    
    # Create indexes
    op.create_index(op.f('ix_spatial_slabs_layer'), 'spatial_slabs', ['layer'], unique=False)
    op.create_index(op.f('ix_spatial_slabs_status'), 'spatial_slabs', ['status'], unique=False)


def downgrade():
    # Drop indexes and columns from spatial_slabs
    op.drop_index(op.f('ix_spatial_slabs_status'), table_name='spatial_slabs')
    op.drop_index(op.f('ix_spatial_slabs_layer'), table_name='spatial_slabs')
    op.drop_column('spatial_slabs', 'original_ai_data')
    op.drop_column('spatial_slabs', 'edited_by_user')
    op.drop_column('spatial_slabs', 'confidence')
    op.drop_column('spatial_slabs', 'status')
    op.drop_column('spatial_slabs', 'layer')
    
    # Drop indexes and columns from spatial_walls
    op.drop_index(op.f('ix_spatial_walls_status'), table_name='spatial_walls')
    op.drop_index(op.f('ix_spatial_walls_layer'), table_name='spatial_walls')
    op.drop_column('spatial_walls', 'original_ai_data')
    op.drop_column('spatial_walls', 'edited_by_user')
    op.drop_column('spatial_walls', 'confidence')
    op.drop_column('spatial_walls', 'status')
    op.drop_column('spatial_walls', 'layer')
    
    # Drop indexes and columns from spatial_beams
    op.drop_index(op.f('ix_spatial_beams_status'), table_name='spatial_beams')
    op.drop_index(op.f('ix_spatial_beams_layer'), table_name='spatial_beams')
    op.drop_column('spatial_beams', 'original_ai_data')
    op.drop_column('spatial_beams', 'edited_by_user')
    op.drop_column('spatial_beams', 'confidence')
    op.drop_column('spatial_beams', 'status')
    op.drop_column('spatial_beams', 'layer')
    
    # Drop indexes and columns from spatial_columns
    op.drop_index(op.f('ix_spatial_columns_status'), table_name='spatial_columns')
    op.drop_index(op.f('ix_spatial_columns_layer'), table_name='spatial_columns')
    op.drop_column('spatial_columns', 'original_ai_data')
    op.drop_column('spatial_columns', 'edited_by_user')
    op.drop_column('spatial_columns', 'confidence')
    op.drop_column('spatial_columns', 'status')
    op.drop_column('spatial_columns', 'layer')
