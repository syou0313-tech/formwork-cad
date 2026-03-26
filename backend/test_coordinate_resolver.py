"""
CoordinateResolver テストスクリプト
既存のテストデータでCoordinateResolverが正常に動作するか確認
"""
import asyncio
import sys
sys.path.insert(0, ".")

from src.db.session import async_session_maker
from src.services.coordinate_resolver import CoordinateResolver
from sqlalchemy import text

PROJECT_ID = "a0000000-0000-0000-0000-000000000001"


async def test_resolver():
    print("=== CoordinateResolver テスト ===\n")

    async with async_session_maker() as db:
        # 1. 現在の座標を確認
        result = await db.execute(text("""
            SELECT m.name, m.type, m.pos_x, m.pos_y, m.pos_z
            FROM members m
            JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = :project_id
            ORDER BY m.name
        """), {"project_id": PROJECT_ID})
        members = result.fetchall()

        print("[Before] 現在の座標:")
        for m in members:
            print(f"  {m[0]} ({m[1]}): x={m[2]}, y={m[3]}, z={m[4]}")

        # 2. CoordinateResolverを実行
        print("\n[Execute] CoordinateResolver.resolve_coordinates()...")
        count = await CoordinateResolver.resolve_coordinates(db, PROJECT_ID)
        print(f"  更新された部材数: {count}")

        # 3. 解決後の座標を確認
        result = await db.execute(text("""
            SELECT m.name, m.type, m.pos_x, m.pos_y, m.pos_z
            FROM members m
            JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = :project_id
            ORDER BY m.name
        """), {"project_id": PROJECT_ID})
        members = result.fetchall()

        print("\n[After] 解決後の座標:")
        for m in members:
            print(f"  {m[0]} ({m[1]}): x={m[2]}, y={m[3]}, z={m[4]}")

        # 4. 外周寸法検証
        print("\n[Validate] 外周寸法検証...")
        validation = await CoordinateResolver.validate_total_dimensions(
            db, PROJECT_ID,
            expected_width=5.5,  # テストデータの想定幅
            expected_depth=1.0   # テストデータの想定奥行
        )
        print(f"  検証結果: {validation}")

if __name__ == "__main__":
    asyncio.run(test_resolver())
