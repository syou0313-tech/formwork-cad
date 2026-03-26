"""enhance_material_master

Revision ID: enhance_material_001
Revises: 
Create Date: 2025-12-07 06:17:00

材料マスタをプロ仕様に拡張
- ロス率、レンタル区分、最小発注単位
- 仕入先情報、重量、標準歩掛
- 単価更新日、地域別価格差
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import sqlite

# revision identifiers, used by Alembic.
revision = 'enhance_material_001'
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    """材料マスタに9項目を追加"""
    # 全てnullable=Trueで既存データへの影響を回避
    with op.batch_alter_table('materials', schema=None) as batch_op:
        batch_op.add_column(sa.Column('loss_rate', sa.Numeric(precision=5, scale=2), nullable=True, comment='ロス率(%)'))
        batch_op.add_column(sa.Column('rental_purchase_type', sa.String(length=20), nullable=True, comment='レンタル/購入区分'))
        batch_op.add_column(sa.Column('min_order_unit', sa.Numeric(precision=10, scale=2), nullable=True, comment='最小発注単位'))
        batch_op.add_column(sa.Column('supplier_name', sa.String(length=200), nullable=True, comment='仕入先名'))
        batch_op.add_column(sa.Column('supplier_code', sa.String(length=50), nullable=True, comment='仕入先コード'))
        batch_op.add_column(sa.Column('weight_kg', sa.Numeric(precision=10, scale=2), nullable=True, comment='重量(kg)'))
        batch_op.add_column(sa.Column('standard_productivity', sa.Numeric(precision=10, scale=4), nullable=True, comment='標準歩掛(人工/単位)'))
        batch_op.add_column(sa.Column('price_update_date', sa.DateTime(timezone=True), nullable=True, comment='単価更新日'))
        batch_op.add_column(sa.Column('regional_price_diff', sa.JSON(), nullable=True, comment='地域別価格差'))


def downgrade():
    """ロールバック: 追加したカラムを削除"""
    with op.batch_alter_table('materials', schema=None) as batch_op:
        batch_op.drop_column('regional_price_diff')
        batch_op.drop_column('price_update_date')
        batch_op.drop_column('standard_productivity')
        batch_op.drop_column('weight_kg')
        batch_op.drop_column('supplier_code')
        batch_op.drop_column('supplier_name')
        batch_op.drop_column('min_order_unit')
        batch_op.drop_column('rental_purchase_type')
        batch_op.drop_column('loss_rate')
