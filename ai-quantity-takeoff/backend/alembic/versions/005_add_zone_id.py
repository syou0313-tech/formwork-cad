"""
打設区画マイグレーション

部材テーブルにzone_idカラムを追加し、区画別積算を可能にする
"""

from alembic import op
import sqlalchemy as sa

# revision identifiers
revision = '005_add_zone_id'
down_revision = '004_master_specs'  # 004の後に配置
branch_labels = None
depends_on = None

def upgrade():
    # 部材テーブルにzone_idカラムを追加
    op.add_column('project_walls', sa.Column('zone_id', sa.String(50), nullable=True, comment='打設区画ID'))
    op.add_column('project_columns', sa.Column('zone_id', sa.String(50), nullable=True, comment='打設区画ID'))
    op.add_column('project_beams', sa.Column('zone_id', sa.String(50), nullable=True, comment='打設区画ID'))
    op.add_column('project_slabs', sa.Column('zone_id', sa.String(50), nullable=True, comment='打設区画ID'))
    
    # インデックス作成（区画別クエリの高速化）
    op.create_index('ix_walls_zone_id', 'project_walls', ['zone_id'])
    op.create_index('ix_columns_zone_id', 'project_columns', ['zone_id'])
    op.create_index('ix_beams_zone_id', 'project_beams', ['zone_id'])
    op.create_index('ix_slabs_zone_id', 'project_slabs', ['zone_id'])
    
    # 複合インデックス（プロジェクト+区画での検索を高速化）
    op.create_index('ix_walls_project_zone', 'project_walls', ['project_id', 'zone_id'])
    op.create_index('ix_columns_project_zone', 'project_columns', ['project_id', 'zone_id'])
    op.create_index('ix_beams_project_zone', 'project_beams', ['project_id', 'zone_id'])
    op.create_index('ix_slabs_project_zone', 'project_slabs', ['project_id', 'zone_id'])

def downgrade():
    # 複合インデックス削除
    op.drop_index('ix_slabs_project_zone', table_name='project_slabs')
    op.drop_index('ix_beams_project_zone', table_name='project_beams')
    op.drop_index('ix_columns_project_zone', table_name='project_columns')
    op.drop_index('ix_walls_project_zone', table_name='project_walls')
    
    # インデックス削除
    op.drop_index('ix_slabs_zone_id', table_name='project_slabs')
    op.drop_index('ix_beams_zone_id', table_name='project_beams')
    op.drop_index('ix_columns_zone_id', table_name='project_columns')
    op.drop_index('ix_walls_zone_id', table_name='project_walls')
    
    # カラム削除
    op.drop_column('project_slabs', 'zone_id')
    op.drop_column('project_beams', 'zone_id')
    op.drop_column('project_columns', 'zone_id')
    op.drop_column('project_walls', 'zone_id')
