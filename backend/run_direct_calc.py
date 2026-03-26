"""
直接型枠計算を実行するスクリプト
Celeryを経由せずに同期的に計算を実行
"""
import asyncio
import sys
sys.path.insert(0, ".")

from src.db.session import async_session_maker
from src.services.spatial_calculation_service import SpatialCalculationService
from sqlalchemy import text

PROJECT_ID = "a0000000-0000-0000-0000-000000000001"

async def run_calculation():
    print("=== 直接型枠計算実行 ===")
    
    async with async_session_maker() as db:
        # 1. 現状確認
        result = await db.execute(text("""
            SELECT m.type, m.name, 
                   m.geometry IS NOT NULL as has_2d,
                   m.solid_geometry IS NOT NULL as has_solid,
                   m.net_geometry IS NOT NULL as has_net
            FROM members m
            JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = :project_id
            ORDER BY m.name
        """), {"project_id": PROJECT_ID})
        members = result.fetchall()
        print("\n[Before] メンバー状態:")
        for m in members:
            print(f"  {m[0]} {m[1]}: 2D={m[2]}, Solid={m[3]}, Net={m[4]}")
        
        # 2. Net Geometry計算 (まだ計算されていない場合)
        print("\n[Step 1] Net Geometry計算...")
        try:
            await SpatialCalculationService.calculate_net_geometries(db, PROJECT_ID)
            await db.commit()
            print("  完了")
        except Exception as e:
            print(f"  エラー: {e}")
            await db.rollback()
        
        # 3. 型枠面積計算
        print("\n[Step 2] 型枠面積計算...")
        try:
            await SpatialCalculationService.calculate_quantities(db, PROJECT_ID)
            await db.commit()
            print("  完了")
        except Exception as e:
            print(f"  エラー: {e}")
            import traceback
            traceback.print_exc()
            await db.rollback()
        
        # 4. 結果確認
        result = await db.execute(text("""
            SELECT m.type, m.name, m.formwork_area, m.solid_volume, m.concrete_volume,
                   m.net_geometry IS NOT NULL as has_net
            FROM members m
            JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = :project_id
            ORDER BY m.name
        """), {"project_id": PROJECT_ID})
        members = result.fetchall()
        print("\n[After] 計算結果:")
        for m in members:
            print(f"  {m[0]} {m[1]}: formwork={m[2]}, solid_vol={m[3]}, concrete_vol={m[4]}, has_net={m[5]}")

if __name__ == "__main__":
    asyncio.run(run_calculation())
