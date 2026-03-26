"""
簡易テスト: データベース操作のみ
APIスキーマを使用せず、直接モデルを操作
"""
import asyncio
import sys
sys.path.insert(0, '/app')

from app.db.database import async_session_maker
from app.models.spatial import SpatialColumn, SpatialWall
from app.services.spatial_calculator import SpatialCalculator
from geoalchemy2.shape import from_shape, to_shape
from shapely.geometry import Polygon
from sqlalchemy import select, delete


async def main():
    print("\n🚀 簡易テスト開始\n")
    
    try:
        async with async_session_maker() as session:
            project_id = "test_simple_001"
            
            # クリア
            await session.execute(delete(SpatialColumn).where(SpatialColumn.project_id == project_id))
            await session.execute(delete(SpatialWall).where(SpatialWall.project_id == project_id))
            await session.commit()
            
            print("✅ データベース接続成功")
            
            # 柱を作成
            column_polygon = Polygon([(0.0, 0.0), (0.3, 0.0), (0.3, 0.3), (0.0, 0.3), (0.0, 0.0)])
            column = SpatialColumn(
                project_id=project_id,
                geometry=from_shape(column_polygon, srid=4326),
                width_mm=300,
                depth_mm=300,
                height_mm=3000,
                column_type_name="C1"
            )
            session.add(column)
            await session.commit()
            print("✅ 柱を作成")
            
            # 壁を作成
            wall_polygon = Polygon([(-1.0, 0.1), (1.0, 0.1), (1.0, 0.2), (-1.0, 0.2), (-1.0, 0.1)])
            wall = SpatialWall(
                project_id=project_id,
                geometry=from_shape(wall_polygon, srid=4326),
                thickness_mm=150,
                height_mm=3000,
                wall_type_name="W1"
            )
            session.add(wall)
            await session.commit()
            print("✅ 壁を作成")
            
            # SpatialCalculatorを実行
            calculator = SpatialCalculator(session)
            results = await calculator.calculate_net_geometries(project_id)
            print(f"✅ 建築的ブール演算完了: {results}")
            
            # 結果を確認
            stmt = select(SpatialColumn).where(SpatialColumn.project_id == project_id)
            result = await session.execute(stmt)
            calc_column = result.scalar_one()
            
            print(f"\n柱の計算結果:")
            print(f"  体積: {calc_column.net_volume_m3:.4f} m³")
            print(f"  型枠: {calc_column.formwork_area_sqm:.4f} m²")
            print(f"  net_geometry: {'✅ 生成済み' if calc_column.net_geometry else '❌ なし'}")
            
            stmt = select(SpatialWall).where(SpatialWall.project_id == project_id)
            result = await session.execute(stmt)
            calc_wall = result.scalar_one()
            
            print(f"\n壁の計算結果:")
            print(f"  総面積: {calc_wall.gross_area_sqm:.4f} m²")
            print(f"  控除面積: {calc_wall.deduction_area_sqm:.4f} m²")
            print(f"  正味面積: {calc_wall.net_area_sqm:.4f} m²")
            print(f"  net_geometry: {'✅ 生成済み' if calc_wall.net_geometry else '❌ なし'}")
            
            # クリーンアップ
            await session.execute(delete(SpatialColumn).where(SpatialColumn.project_id == project_id))
            await session.execute(delete(SpatialWall).where(SpatialWall.project_id == project_id))
            await session.commit()
            
            print("\n🎉 全てのテストが成功しました！")
            return 0
            
    except Exception as e:
        print(f"\n❌ エラー: {e}")
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    exit_code = asyncio.run(main())
    sys.exit(exit_code)
