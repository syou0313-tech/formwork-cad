"""
データベースインデックス追加マイグレーション

パフォーマンス最適化のため、頻繁に検索される列にインデックスを追加
"""
from alembic import op


def upgrade():
    """インデックスを追加"""
    
    # 材料マスタのインデックス
    op.create_index('ix_materials_category', 'materials', ['category'])
    op.create_index('ix_materials_supplier_code', 'materials', ['supplier_code'])
    op.create_index('ix_materials_is_active', 'materials', ['is_active'])
    
    # 労務マスタのインデックス
    op.create_index('ix_labor_types_grade', 'labor_types', ['grade'])
    op.create_index('ix_labor_types_employment_type', 'labor_types', ['employment_type'])
    
    # 歩掛マスタのインデックス
    op.create_index('ix_labor_productivities_formwork_type_id', 'labor_productivities', ['formwork_type_id'])
    op.create_index('ix_labor_productivities_labor_type_id', 'labor_productivities', ['labor_type_id'])
    
    # 積算明細のインデックス
    op.create_index('ix_estimation_items_estimation_id', 'estimation_items', ['estimation_id'])
    op.create_index('ix_estimation_items_item_type', 'estimation_items', ['item_type'])


def downgrade():
    """インデックスを削除"""
    
    # 材料マスタ
    op.drop_index('ix_materials_category')
    op.drop_index('ix_materials_supplier_code')
    op.drop_index('ix_materials_is_active')
    
    # 労務マスタ
    op.drop_index('ix_labor_types_grade')
    op.drop_index('ix_labor_types_employment_type')
    
    # 歩掛マスタ
    op.drop_index('ix_labor_productivities_formwork_type_id')
    op.drop_index('ix_labor_productivities_labor_type_id')
    
    # 積算明細
    op.drop_index('ix_estimation_items_estimation_id')
    op.drop_index('ix_estimation_items_item_type')
