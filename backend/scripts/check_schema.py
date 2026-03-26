"""
テーブルスキーマ確認スクリプト
"""
import psycopg2

conn = psycopg2.connect(
    host="localhost",
    port=5432,
    database="formwork",
    user="postgres",
    password="postgres"
)

cur = conn.cursor()

# membersテーブルのカラム一覧を取得
cur.execute("""
    SELECT column_name, data_type, is_nullable
    FROM information_schema.columns
    WHERE table_name = 'members'
    ORDER BY ordinal_position
""")

columns = cur.fetchall()

print("=== membersテーブルのカラム一覧 ===")
for col in columns:
    print(f"  {col[0]}: {col[1]} (nullable: {col[2]})")

# needs_review カラムが存在するか確認
needs_review_exists = any(col[0] == 'needs_review' for col in columns)
print(f"\nneeds_review カラム存在: {needs_review_exists}")

cur.close()
conn.close()
