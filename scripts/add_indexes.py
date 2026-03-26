"""
データベースインデックス追加スクリプト
"""
from sqlalchemy import create_engine, text
from src.core.config import settings

engine = create_engine(settings.database_url)

# インデックス追加SQL
indexes = [
    # 材料マスタ
    "CREATE INDEX IF NOT EXISTS ix_materials_category ON materials(category)",
    "CREATE INDEX IF NOT EXISTS ix_materials_supplier_code ON materials(supplier_code)",
    "CREATE INDEX IF NOT EXISTS ix_materials_is_active ON materials(is_active)",
    
    # 労務マスタ
    "CREATE INDEX IF NOT EXISTS ix_labor_types_grade ON labor_types(grade)",
    "CREATE INDEX IF NOT EXISTS ix_labor_types_employment_type ON labor_types(employment_type)",
    
    # 歩掛マスタ
    "CREATE INDEX IF NOT EXISTS ix_labor_productivities_formwork_type_id ON labor_productivities(formwork_type_id)",
    "CREATE INDEX IF NOT EXISTS ix_labor_productivities_labor_type_id ON labor_productivities(labor_type_id)",
    
    # 積算明細
    "CREATE INDEX IF NOT EXISTS ix_estimation_items_estimation_id ON estimation_items(estimation_id)",
    "CREATE INDEX IF NOT EXISTS ix_estimation_items_item_type ON estimation_items(item_type)",
]

print("データベースインデックスを追加中...")

with engine.connect() as conn:
    for sql in indexes:
        try:
            conn.execute(text(sql))
            print(f"✓ {sql}")
        except Exception as e:
            print(f"✗ {sql}: {e}")
    
    conn.commit()

print("完了!")
