"""
労務マスタを拡張するマイグレーションスクリプト
"""
from sqlalchemy import create_engine, text, inspect

# データベースURL
DATABASE_URL = "sqlite:////app/data/formwork_estimation.db"
engine = create_engine(DATABASE_URL)

print("=" * 60)
print("労務マスタ拡張マイグレーション")
print("=" * 60)

# 既存のカラムを確認
inspector = inspect(engine)
existing_columns = [col['name'] for col in inspector.get_columns('labor_types')]
print(f"\n既存のカラム数: {len(existing_columns)}")

# 追加するカラム定義
new_columns = [
    ("hourly_wage", "NUMERIC(10, 2)"),
    ("social_insurance_rate", "NUMERIC(5, 2)"),
    ("allowance_amount", "NUMERIC(10, 2)"),
    ("qualification", "VARCHAR(200)"),
    ("grade", "INTEGER"),
    ("employment_type", "VARCHAR(20)"),
    ("regional_wage", "TEXT"),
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
                sql = f"ALTER TABLE labor_types ADD COLUMN {col_name} {col_type}"
                conn.execute(text(sql))
                print(f"  [ADD]  {col_name} {col_type}")
                added_count += 1
            except Exception as e:
                print(f"  [ERROR] {col_name}: {e}")

print("\n" + "=" * 60)
print(f"完了: 追加={added_count}, スキップ={skipped_count}")
print("=" * 60)

# 最終確認
final_columns = [col['name'] for col in inspector.get_columns('labor_types')]
print(f"\n最終カラム数: {len(final_columns)}")
print("マイグレーション成功!")
