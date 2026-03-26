"""add_net_geometry_to_spatial_models

Revision ID: add_net_geometry_001
Revises: 
Create Date: 2025-12-19 03:55:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import geoalchemy2  # 空間型のインポートを強制

# revision identifiers, used by Alembic.
revision: str = 'add_net_geometry_001'
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """
    net_geometryカラムを追加
    建築的ブール演算の結果を永続化するためのMULTIPOLYGON型カラム
    """
    # spatial_columns テーブル
    op.add_column(
        'spatial_columns',
        sa.Column(
            'net_geometry',
            geoalchemy2.Geometry(geometry_type='MULTIPOLYGON', srid=4326, spatial_index=True),
            nullable=True,
            comment='減算後のジオメトリ（建築的ブール演算の結果）'
        )
    )
    
    # spatial_beams テーブル
    op.add_column(
        'spatial_beams',
        sa.Column(
            'net_geometry',
            geoalchemy2.Geometry(geometry_type='MULTIPOLYGON', srid=4326, spatial_index=True),
            nullable=True,
            comment='減算後のジオメトリ（建築的ブール演算の結果）'
        )
    )
    
    # spatial_walls テーブル
    op.add_column(
        'spatial_walls',
        sa.Column(
            'net_geometry',
            geoalchemy2.Geometry(geometry_type='MULTIPOLYGON', srid=4326, spatial_index=True),
            nullable=True,
            comment='減算後のジオメトリ（建築的ブール演算の結果）'
        )
    )
    
    # spatial_slabs テーブル
    op.add_column(
        'spatial_slabs',
        sa.Column(
            'net_geometry',
            geoalchemy2.Geometry(geometry_type='MULTIPOLYGON', srid=4326, spatial_index=True),
            nullable=True,
            comment='減算後のジオメトリ（建築的ブール演算の結果）'
        )
    )
    
    # 空間インデックスの作成（PostGISが自動で作成するが、明示的に確認）
    op.execute("CREATE INDEX IF NOT EXISTS idx_spatial_columns_net_geometry ON spatial_columns USING GIST (net_geometry);")
    op.execute("CREATE INDEX IF NOT EXISTS idx_spatial_beams_net_geometry ON spatial_beams USING GIST (net_geometry);")
    op.execute("CREATE INDEX IF NOT EXISTS idx_spatial_walls_net_geometry ON spatial_walls USING GIST (net_geometry);")
    op.execute("CREATE INDEX IF NOT EXISTS idx_spatial_slabs_net_geometry ON spatial_slabs USING GIST (net_geometry);")


def downgrade() -> None:
    """
    net_geometryカラムを削除
    """
    # インデックスの削除
    op.execute("DROP INDEX IF EXISTS idx_spatial_columns_net_geometry;")
    op.execute("DROP INDEX IF EXISTS idx_spatial_beams_net_geometry;")
    op.execute("DROP INDEX IF EXISTS idx_spatial_walls_net_geometry;")
    op.execute("DROP INDEX IF EXISTS idx_spatial_slabs_net_geometry;")
    
    # カラムの削除
    op.drop_column('spatial_slabs', 'net_geometry')
    op.drop_column('spatial_walls', 'net_geometry')
    op.drop_column('spatial_beams', 'net_geometry')
    op.drop_column('spatial_columns', 'net_geometry')
