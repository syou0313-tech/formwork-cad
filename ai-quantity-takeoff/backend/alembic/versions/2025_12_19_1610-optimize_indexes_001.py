"""optimize spatial indexes

Revision ID: optimize_indexes_001
Revises: 0436129030f1
Create Date: 2025-12-19 16:10:00

"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'optimize_indexes_001'
down_revision: Union[str, None] = '0436129030f1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """
    project_idとgeometryの複合インデックスを作成
    
    理由:
    - WHERE project_id = ? AND ST_Intersects(geometry, ?)のクエリが頻繁
    - project_idでフィルタ後、空間インデックスを使用することで効率化
    """
    # 複合インデックス（BTree + GiST）
    # PostgreSQL 11+のINCLUDE構文を使用
    op.execute("""
        CREATE INDEX IF NOT EXISTS idx_spatial_columns_project_geom 
        ON spatial_columns (project_id) 
        INCLUDE (geometry);
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS idx_spatial_beams_project_geom 
        ON spatial_beams (project_id) 
        INCLUDE (geometry);
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS idx_spatial_walls_project_geom 
        ON spatial_walls (project_id) 
        INCLUDE (geometry);
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS idx_spatial_slabs_project_geom 
        ON spatial_slabs (project_id) 
        INCLUDE (geometry);
    """)
    
    # 統計情報の更新
    # NOTE: VACUUMはトランザクション内で実行できないため、コメントアウト
    # マイグレーション完了後に手動で実行してください:
    # VACUUM ANALYZE spatial_columns;
    # VACUUM ANALYZE spatial_beams;
    # VACUUM ANALYZE spatial_walls;
    # VACUUM ANALYZE spatial_slabs;
    # op.execute("VACUUM ANALYZE spatial_columns;")
    # op.execute("VACUUM ANALYZE spatial_beams;")
    # op.execute("VACUUM ANALYZE spatial_walls;")
    # op.execute("VACUUM ANALYZE spatial_slabs;")


def downgrade() -> None:
    """複合インデックスを削除"""
    op.execute("DROP INDEX IF EXISTS idx_spatial_columns_project_geom;")
    op.execute("DROP INDEX IF EXISTS idx_spatial_beams_project_geom;")
    op.execute("DROP INDEX IF EXISTS idx_spatial_walls_project_geom;")
    op.execute("DROP INDEX IF EXISTS idx_spatial_slabs_project_geom;")
