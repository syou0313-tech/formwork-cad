"""add original_pdf_path to drawings

Revision ID: 004_add_original_pdf_path
Revises: 003_add_affine_matrix
Create Date: 2025-12-23

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '004_add_original_pdf_path'
down_revision = '003_add_affine_matrix'
branch_labels = None
depends_on = None


def upgrade():
    """
    drawingsテーブルにoriginal_pdf_pathカラムを追加
    
    このカラムは元のPDFファイルのパスを保存するために使用されます。
    ベクター抽出APIはこのパスを使用してPDFから線を抽出します。
    """
    op.add_column('drawings', 
        sa.Column('original_pdf_path', sa.String(), nullable=True)
    )
    print("✅ Added original_pdf_path column to drawings table")


def downgrade():
    """
    original_pdf_pathカラムを削除
    """
    op.drop_column('drawings', 'original_pdf_path')
    print("✅ Removed original_pdf_path column from drawings table")
