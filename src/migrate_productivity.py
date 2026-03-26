"""
歩掛マスタを拡張するマイグレーションスクリプト
"""
from sqlalchemy import create_engine, text, inspect

DATABASE_URL = "sqlite:////app/data/formwork_estimation.db"
engine = create_engine(DATABASE_URL)

print("=" * 60)
print("歩掛マスタ拡張マイグレーション")
print("=" * 60)

inspector = inspect(engine)
existing_columns = [col['name'] for col in inspector.get_columns('labor_productivities')]
print(f"\n既存のカラム数: {len(existing_columns)}")

new_columns = [
    ("base_productivity", "NUMERIC(10, 4)"),
    ("height_factor", "NUMERIC(5, 2) DEFAULT 1.0"),
    ("narrow_space_factor", "NUMERIC(5, 2) DEFAULT 1.0"),
    ("winter_factor", "NUMERIC(5, 2) DEFAULT 1.0"),
    ("min_productivity", "NUMERIC(10, 4)"),
    ("max_productivity", "NUMERIC(10, 4)"),
    ("work_detail", "VARCHAR(50)"),
    ("machine_required", "BOOLEAN DEFAULT 0"),
    ("actual_performance", "TEXT"),
]

added_count = 0
skipped_count = 0

with engine.begin() as conn:
    for col_name, col_type in new_columns:
        if col_name in existing_columns:
            print(f"  [SKIP] {col_name} - 既に存在")
            skipped_count += 1
        else:
            try:
                sql = f"ALTER TABLE labor_productivities ADD COLUMN {col_name} {col_type}"
                conn.execute(text(sql))
                print(f"  [ADD]  {col_name} {col_type}")
                added_count += 1
            except Exception as e:
                print(f"  [ERROR] {col_name}: {e}")

print("\n" + "=" * 60)
print(f"完了: 追加={added_count}, スキップ={skipped_count}")
print("=" * 60)

final_columns = [col['name'] for col in inspector.get_columns('labor_productivities')]
print(f"\n最終カラム数: {len(final_columns)}")
print("マイグレーション成功!")
