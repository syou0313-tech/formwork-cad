"""add design_vectors table

Revision ID: 002_add_design_vectors
Revises: enhance_material_001_enhance_material_master
Create Date: 2025-12-23

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = '002_add_design_vectors'
down_revision = 'enhance_material_001_enhance_material_master'
branch_labels = None
depends_on = None


def upgrade():
    """
    設計図面ベクターデータテーブルを作成
    PDF図面から抽出したベクターパス（線分、曲線、ポリゴン）を格納
    """
    # PostGIS拡張を有効化（既に有効な場合はスキップされる）
    op.execute('CREATE EXTENSION IF NOT EXISTS postgis')
    
    # design_vectorsテーブルを作成
    op.create_table(
        'design_vectors',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('drawing_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('drawings.id', ondelete='CASCADE'), nullable=False),
        sa.Column('layer_name', sa.String(100), nullable=True, comment='レイヤー名（壁、柱、梁など）'),
        sa.Column('vector_type', sa.String(50), nullable=False, comment='ベクタータイプ（line, polyline, rect, polygon）'),
        sa.Column('stroke_width', sa.Float, nullable=True, comment='線の太さ（ピクセル）'),
        sa.Column('color', postgresql.JSONB, nullable=True, comment='色情報 [R, G, B]'),
        sa.Column('properties', postgresql.JSONB, nullable=True, comment='その他のプロパティ'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), onupdate=sa.func.now(), nullable=False),
    )
    
    # PostGIS GEOMETRY カラムを追加（LINESTRING型、平面座標系 SRID=0）
    op.execute("""
        ALTER TABLE design_vectors 
        ADD COLUMN geom GEOMETRY(LINESTRING, 0)
    """)
    
    # GiSTインデックスを作成（空間検索の高速化）
    op.execute("""
        CREATE INDEX idx_design_vectors_geom 
        ON design_vectors 
        USING GIST (geom)
    """)
    
    # drawing_idのインデックスを作成
    op.create_index('idx_design_vectors_drawing_id', 'design_vectors', ['drawing_id'])
    
    # layer_nameのインデックスを作成
    op.create_index('idx_design_vectors_layer', 'design_vectors', ['layer_name'])


def downgrade():
    """
    design_vectorsテーブルを削除
    """
    op.drop_index('idx_design_vectors_layer', table_name='design_vectors')
    op.drop_index('idx_design_vectors_drawing_id', table_name='design_vectors')
    op.execute('DROP INDEX IF EXISTS idx_design_vectors_geom')
    op.drop_table('design_vectors')
