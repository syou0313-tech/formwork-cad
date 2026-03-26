"""add affine matrix to projects

Revision ID: 003_add_affine_matrix
Revises: 002_add_design_vectors
Create Date: 2025-12-23

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = '003_add_affine_matrix'
down_revision = '002_add_design_vectors'
branch_labels = None
depends_on = None


def upgrade():
    """
    Projectsテーブルにアフィン変換関連カラムを追加
    """
    # affine_matrix カラムを追加（JSONB型で2x3行列を格納）
    op.add_column('projects', 
        sa.Column('affine_matrix', postgresql.JSONB, nullable=True, 
                  comment='アフィン変換行列 [[a,b,tx], [c,d,ty]]'))
    
    # calibration_residuals カラムを追加（最小二乗法の残差）
    op.add_column('projects', 
        sa.Column('calibration_residuals', sa.Float, nullable=True, 
                  comment='キャリブレーション残差（mm）'))
    
    # calibration_rmse カラムを追加（二乗平均平方根誤差）
    op.add_column('projects', 
        sa.Column('calibration_rmse', sa.Float, nullable=True, 
                  comment='キャリブレーションRMSE（mm）'))
    
    # calibration_points カラムを追加（制御点の情報）
    op.add_column('projects', 
        sa.Column('calibration_points', postgresql.JSONB, nullable=True, 
                  comment='キャリブレーション制御点 [{"pixel":[x,y], "real_mm":[x,y], "label":"..."}]'))


def downgrade():
    """
    追加したカラムを削除
    """
    op.drop_column('projects', 'calibration_points')
    op.drop_column('projects', 'calibration_rmse')
    op.drop_column('projects', 'calibration_residuals')
    op.drop_column('projects', 'affine_matrix')
