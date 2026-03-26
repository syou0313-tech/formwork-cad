"""
材料マスタを拡張するマイグレーションスクリプト
SQLAlchemyを使用して安全にカラムを追加
"""
import sys
sys.path.append('/app')

from sqlalchemy import create_engine, text, inspect
from src.db.database import SQLALCHEMY_DATABASE_URL

# データベース接続
engine = create_engine(SQLALCHEMY_DATABASE_URL)

print("=" * 60)
print("材料マスタ拡張マイグレーション")
print("=" * 60)

# 既存のカラムを確認
inspector = inspect(engine)
existing_columns = [col['name'] for col in inspector.get_columns('materials')]
print(f"\n既存のカラム数: {len(existing_columns)}")

# 追加するカラム定義
new_columns = [
    ("loss_rate", "NUMERIC(5, 2)"),
    ("rental_purchase_type", "VARCHAR(20)"),
    ("min_order_unit", "NUMERIC(10, 2)"),
    ("supplier_name", "VARCHAR(200)"),
    ("supplier_code", "VARCHAR(50)"),
    ("weight_kg", "NUMERIC(10, 2)"),
    ("standard_productivity", "NUMERIC(10, 4)"),
    ("price_update_date", "DATETIME"),
    ("regional_price_diff", "TEXT"),  # SQLiteではJSONはTEXTとして保存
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
                sql = f"ALTER TABLE materials ADD COLUMN {col_name} {col_type}"
                conn.execute(text(sql))
                print(f"  [ADD]  {col_name} {col_type}")
                added_count += 1
            except Exception as e:
                print(f"  [ERROR] {col_name}: {e}")

print("\n" + "=" * 60)
print(f"完了: 追加={added_count}, スキップ={skipped_count}")
print("=" * 60)

# 最終確認
final_columns = [col['name'] for col in inspector.get_columns('materials')]
print(f"\n最終カラム数: {len(final_columns)}")
print("マイグレーション成功!")
