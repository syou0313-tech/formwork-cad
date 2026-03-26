"""
マスタ仕様テーブルのマイグレーション

型枠仕様のマスタデータを保存するテーブルを作成
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID
import uuid

# revision identifiers
revision = '004_master_specs'
down_revision = 'optimize_indexes_001'  # 既存の最新マイグレーション
branch_labels = None
depends_on = None

def upgrade():
    # master_specsテーブル作成
    op.create_table(
        'master_specs',
        sa.Column('id', UUID(as_uuid=True), primary_key=True, default=uuid.uuid4),
        sa.Column('project_id', UUID(as_uuid=True), sa.ForeignKey('projects.id', ondelete='CASCADE'), nullable=False),
        sa.Column('formwork_type', sa.String(50), nullable=False, comment='型枠種別（普通合板/化粧/打放し）'),
        sa.Column('finish_type', sa.String(100), nullable=True, comment='仕上げ指定'),
        sa.Column('special_notes', sa.Text, nullable=True, comment='特記事項'),
        sa.Column('confidence', sa.Float, nullable=False, default=0.0, comment='抽出の信頼度'),
        sa.Column('created_at', sa.DateTime, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now())
    )
    
    # インデックス作成
    op.create_index('ix_master_specs_project_id', 'master_specs', ['project_id'])
    op.create_index('ix_master_specs_formwork_type', 'master_specs', ['formwork_type'])
    
    # 部材テーブルにspec_idカラムを追加
    op.add_column('project_walls', sa.Column('spec_id', UUID(as_uuid=True), sa.ForeignKey('master_specs.id', ondelete='SET NULL'), nullable=True))
    op.add_column('project_columns', sa.Column('spec_id', UUID(as_uuid=True), sa.ForeignKey('master_specs.id', ondelete='SET NULL'), nullable=True))
    op.add_column('project_beams', sa.Column('spec_id', UUID(as_uuid=True), sa.ForeignKey('master_specs.id', ondelete='SET NULL'), nullable=True))
    op.add_column('project_slabs', sa.Column('spec_id', UUID(as_uuid=True), sa.ForeignKey('master_specs.id', ondelete='SET NULL'), nullable=True))

def downgrade():
    # 部材テーブルからspec_idカラムを削除
    op.drop_column('project_slabs', 'spec_id')
    op.drop_column('project_beams', 'spec_id')
    op.drop_column('project_columns', 'spec_id')
    op.drop_column('project_walls', 'spec_id')
    
    # インデックス削除
    op.drop_index('ix_master_specs_formwork_type')
    op.drop_index('ix_master_specs_project_id')
    
    # テーブル削除
    op.drop_table('master_specs')
