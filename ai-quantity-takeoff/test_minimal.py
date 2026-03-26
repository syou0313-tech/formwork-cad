"""
最小限テスト: SpatialCalculatorの動作確認
"""
import asyncio
import sys
sys.path.insert(0, '/app')

# 先にdatabase.pyをインポートしてBaseを初期化
from app.db.database import async_session_maker, Base, engine

async def main():
    print("\n🚀 最小限テスト開始\n")
    
    try:
        # データベース初期化
        async with engine.begin() as conn:
            # テーブルが存在することを確認
            from sqlalchemy import text
            result = await conn.execute(text(
                "SELECT table_name FROM information_schema.tables WHERE table_name='spatial_columns'"
            ))
            table_exists = result.fetchone()
            
            if table_exists:
                print("✅ spatial_columnsテーブルが存在します")
            else:
                print("❌ spatial_columnsテーブルが見つかりません")
                return 1
        
        # モデルをインポート
        from app.models.spatial import SpatialColumn, SpatialWall
        from app.services.spatial_calculator import SpatialCalculator
        from geoalchemy2.shape import from_shape
        from shapely.geometry import Polygon
        from sqlalchemy import select, delete
        
        async with async_session_maker() as session:
            project_id = "test_minimal_001"
            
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
            print("\n建築的ブール演算を実行中...")
            calculator = SpatialCalculator(session)
            results = await calculator.calculate_net_geometries(project_id)
            print(f"✅ 建築的ブール演算完了")
            print(f"   計算した柱: {results['columns']}本")
            print(f"   計算した壁: {results['walls']}枚")
            
            # 結果を確認
            stmt = select(SpatialColumn).where(SpatialColumn.project_id == project_id)
            result = await session.execute(stmt)
            calc_column = result.scalar_one()
            
            print(f"\n【柱の計算結果】")
            print(f"  体積: {calc_column.net_volume_m3:.4f} m³ (期待値: 0.27 m³)")
            print(f"  型枠: {calc_column.formwork_area_sqm:.4f} m² (期待値: 3.6 m²)")
            print(f"  net_geometry: {'✅ 生成済み' if calc_column.net_geometry else '❌ なし'}")
            
            stmt = select(SpatialWall).where(SpatialWall.project_id == project_id)
            result = await session.execute(stmt)
            calc_wall = result.scalar_one()
            
            print(f"\n【壁の計算結果】")
            print(f"  総面積: {calc_wall.gross_area_sqm:.4f} m²")
            print(f"  控除面積: {calc_wall.deduction_area_sqm:.4f} m²")
            print(f"  正味面積: {calc_wall.net_area_sqm:.4f} m²")
            print(f"  net_geometry: {'✅ 生成済み' if calc_wall.net_geometry else '❌ なし'}")
            
            # 検証
            volume_ok = abs(calc_column.net_volume_m3 - 0.27) < 0.01
            formwork_ok = abs(calc_column.formwork_area_sqm - 3.6) < 0.1
            deduction_ok = calc_wall.deduction_area_sqm > 0
            
            # クリーンアップ
            await session.execute(delete(SpatialColumn).where(SpatialColumn.project_id == project_id))
            await session.execute(delete(SpatialWall).where(SpatialWall.project_id == project_id))
            await session.commit()
            
            if volume_ok and formwork_ok and deduction_ok:
                print("\n🎉 全てのテストが成功しました！")
                print("\nPhase 1-2の実装が正しく動作しています:")
                print("  ✅ PostGIS統合")
                print("  ✅ 空間データモデル（net_geometryカラム）")
                print("  ✅ 建築的ブール演算（優先順位: 柱 > 壁）")
                print("  ✅ 型枠面積算出")
                return 0
            else:
                print("\n⚠️ 一部の検証が失敗しました")
                return 1
            
    except Exception as e:
        print(f"\n❌ エラー: {e}")
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    exit_code = asyncio.run(main())
    sys.exit(exit_code)
