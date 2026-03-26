"""
キャリブレーション機能のテストスクリプト
データベースマイグレーションが正しく実行されたか確認
"""

import asyncio
from sqlalchemy import text
from app.db.database import get_db

async def test_calibration_schema():
    """projectsテーブルにキャリブレーション関連カラムが追加されているか確認"""
    async for db in get_db():
        try:
            # キャリブレーション関連カラムの存在確認
            query = text("""
                SELECT column_name, data_type, is_nullable
                FROM information_schema.columns
                WHERE table_name = 'projects'
                AND (column_name LIKE '%calibration%' OR column_name = 'scale')
                ORDER BY column_name;
            """)
            
            result = await db.execute(query)
            columns = result.fetchall()
            
            print("✅ キャリブレーション関連カラム:")
            for col in columns:
                print(f"  - {col.column_name}: {col.data_type} (nullable: {col.is_nullable})")
            
            # 期待されるカラムのリスト
            expected_columns = {
                'scale',
                'calibration_point1_x',
                'calibration_point1_y',
                'calibration_point2_x',
                'calibration_point2_y',
                'calibration_distance'
            }
            
            actual_columns = {col.column_name for col in columns}
            
            if expected_columns.issubset(actual_columns):
                print("\n✅ すべての必要なカラムが存在します")
                return True
            else:
                missing = expected_columns - actual_columns
                print(f"\n❌ 不足しているカラム: {missing}")
                return False
                
        except Exception as e:
            print(f"❌ エラー: {e}")
            return False
        finally:
            break

if __name__ == "__main__":
    result = asyncio.run(test_calibration_schema())
    exit(0 if result else 1)
