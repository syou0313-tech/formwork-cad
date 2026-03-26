"""
空間データAPIとSpatialCalculatorの包括的テスト
Phase 1-2の実装を検証
"""
import asyncio
import sys
import json
sys.path.insert(0, '/app')

from app.db.database import async_session_maker
from app.models.spatial import SpatialColumn, SpatialWall
from app.services.spatial_calculator import SpatialCalculator
from geoalchemy2.shape import from_shape, to_shape
from shapely.geometry import Polygon
from sqlalchemy import select, delete


async def test_database_connection():
    """データベース接続テスト"""
    print("\n" + "=" * 60)
    print("テスト1: データベース接続")
    print("=" * 60)
    
    try:
        async with async_session_maker() as session:
            result = await session.execute(select(1))
            value = result.scalar()
            assert value == 1
            print("✅ データベース接続成功")
            return True
    except Exception as e:
        print(f"❌ データベース接続失敗: {e}")
        import traceback
        traceback.print_exc()
        return False


async def test_spatial_table_schema():
    """空間データテーブルスキーマテスト"""
    print("\n" + "=" * 60)
    print("テスト2: 空間データテーブルスキーマ")
    print("=" * 60)
    
    try:
        async with async_session_maker() as session:
            # spatial_columnsテーブルのカラムを確認
            from sqlalchemy import text
            
            result = await session.execute(text("""
                SELECT column_name, data_type 
                FROM information_schema.columns 
                WHERE table_name='spatial_columns'
                ORDER BY ordinal_position
            """))
            
            columns = result.fetchall()
            column_names = [row[0] for row in columns]
            
            # 必須カラムの確認
            required_columns = ['id', 'project_id', 'geometry', 'net_geometry', 
                              'width_mm', 'depth_mm', 'height_mm']
            
            for col in required_columns:
                if col in column_names:
                    print(f"  ✅ {col} カラムが存在します")
                else:
                    print(f"  ❌ {col} カラムが見つかりません")
                    return False
            
            # net_geometryカラムの型を確認
            result = await session.execute(text("""
                SELECT column_name, udt_name 
                FROM information_schema.columns 
                WHERE table_name='spatial_columns' AND column_name='net_geometry'
            """))
            
            net_geom_info = result.fetchone()
            if net_geom_info:
                print(f"  ✅ net_geometry型: {net_geom_info[1]}")
            
            print("✅ テーブルスキーマ検証成功")
            return True
            
    except Exception as e:
        print(f"❌ スキーマ検証失敗: {e}")
        import traceback
        traceback.print_exc()
        return False


async def test_create_spatial_column():
    """柱の作成テスト"""
    print("\n" + "=" * 60)
    print("テスト3: 柱の作成（CRUD）")
    print("=" * 60)
    
    try:
        async with async_session_maker() as session:
            # テストプロジェクトID
            project_id = "test_api_001"
            
            # 既存データをクリア
            await session.execute(delete(SpatialColumn).where(SpatialColumn.project_id == project_id))
            await session.commit()
            
            # 柱のジオメトリを作成（300mm × 300mm）
            column_polygon = Polygon([
                (0.0, 0.0),
                (0.3, 0.0),
                (0.3, 0.3),
                (0.0, 0.3),
                (0.0, 0.0)
            ])
            
            # WKBElementに変換
            wkb_geom = from_shape(column_polygon, srid=4326)
            
            # 柱を作成
            column = SpatialColumn(
                project_id=project_id,
                geometry=wkb_geom,
                width_mm=300,
                depth_mm=300,
                height_mm=3000,
                column_type_name="C1"
            )
            
            session.add(column)
            await session.commit()
            await session.refresh(column)
            
            print(f"  ✅ 柱を作成しました（ID: {column.id}）")
            print(f"     - プロジェクトID: {column.project_id}")
            print(f"     - サイズ: {column.width_mm}mm × {column.depth_mm}mm × {column.height_mm}mm")
            
            # ジオメトリを確認
            if column.geometry:
                shapely_geom = to_shape(column.geometry)
                print(f"     - ジオメトリ型: {shapely_geom.geom_type}")
                print(f"     - 面積: {shapely_geom.area:.6f} 単位²")
            
            # クリーンアップ
            await session.execute(delete(SpatialColumn).where(SpatialColumn.project_id == project_id))
            await session.commit()
            
            print("✅ 柱の作成テスト成功")
            return True
            
    except Exception as e:
        print(f"❌ 柱の作成テスト失敗: {e}")
        import traceback
        traceback.print_exc()
        return False


async def test_spatial_calculator():
    """SpatialCalculatorテスト（建築的ブール演算）"""
    print("\n" + "=" * 60)
    print("テスト4: SpatialCalculator（建築的ブール演算）")
    print("=" * 60)
    
    try:
        async with async_session_maker() as session:
            # テストプロジェクトID
            project_id = "test_calculator_001"
            
            # 既存データをクリア
            await session.execute(delete(SpatialColumn).where(SpatialColumn.project_id == project_id))
            await session.execute(delete(SpatialWall).where(SpatialWall.project_id == project_id))
            await session.commit()
            
            # 柱を作成（中心に配置）
            column_polygon = Polygon([
                (0.0, 0.0),
                (0.3, 0.0),
                (0.3, 0.3),
                (0.0, 0.3),
                (0.0, 0.0)
            ])
            
            column = SpatialColumn(
                project_id=project_id,
                geometry=from_shape(column_polygon, srid=4326),
                width_mm=300,
                depth_mm=300,
                height_mm=3000,
                column_type_name="C1"
            )
            session.add(column)
            
            # 壁を作成（柱と交差）
            wall_polygon = Polygon([
                (-1.0, 0.1),
                (1.0, 0.1),
                (1.0, 0.2),
                (-1.0, 0.2),
                (-1.0, 0.1)
            ])
            
            wall = SpatialWall(
                project_id=project_id,
                geometry=from_shape(wall_polygon, srid=4326),
                thickness_mm=150,
                height_mm=3000,
                wall_type_name="W1"
            )
            session.add(wall)
            
            await session.commit()
            
            print("  ✅ テストデータ作成完了")
            print(f"     - 柱: 300mm × 300mm × 3000mm")
            print(f"     - 壁: 2000mm × 150mm × 3000mm（柱と交差）")
            
            # SpatialCalculatorを実行
            calculator = SpatialCalculator(session)
            results = await calculator.calculate_net_geometries(project_id)
            
            print(f"\n  ✅ 建築的ブール演算完了")
            print(f"     - 計算した柱: {results['columns']}本")
            print(f"     - 計算した壁: {results['walls']}枚")
            
            # 結果を検証
            stmt = select(SpatialColumn).where(SpatialColumn.project_id == project_id)
            result = await session.execute(stmt)
            calculated_column = result.scalar_one()
            
            print(f"\n  【柱の計算結果】")
            print(f"     - 総体積: {calculated_column.gross_volume_m3:.4f} m³")
            print(f"     - 正味体積: {calculated_column.net_volume_m3:.4f} m³")
            print(f"     - 型枠面積: {calculated_column.formwork_area_sqm:.4f} m²")
            
            # 期待値: 0.3m × 0.3m × 3.0m = 0.27 m³
            # 型枠面積: (0.3 + 0.3) * 2 * 3.0 = 3.6 m²
            expected_volume = 0.27
            expected_formwork = 3.6
            
            volume_ok = abs(calculated_column.net_volume_m3 - expected_volume) < 0.01
            formwork_ok = abs(calculated_column.formwork_area_sqm - expected_formwork) < 0.1
            
            if volume_ok and formwork_ok:
                print(f"     ✅ 柱の計算が正確です")
            else:
                print(f"     ⚠️ 柱の計算に誤差があります")
                print(f"        期待値: 体積={expected_volume} m³, 型枠={expected_formwork} m²")
            
            # 壁の結果を検証
            stmt = select(SpatialWall).where(SpatialWall.project_id == project_id)
            result = await session.execute(stmt)
            calculated_wall = result.scalar_one()
            
            print(f"\n  【壁の計算結果】")
            print(f"     - 総面積: {calculated_wall.gross_area_sqm:.4f} m²")
            print(f"     - 控除面積: {calculated_wall.deduction_area_sqm:.4f} m²")
            print(f"     - 正味面積: {calculated_wall.net_area_sqm:.4f} m²")
            print(f"     - 型枠面積: {calculated_wall.formwork_area_sqm:.4f} m²")
            
            # 控除が発生しているか確認
            if calculated_wall.deduction_area_sqm > 0:
                print(f"     ✅ 柱による控除が正しく計算されました")
            else:
                print(f"     ⚠️ 控除が計算されていません")
            
            # net_geometryが生成されているか確認
            if calculated_column.net_geometry and calculated_wall.net_geometry:
                print(f"\n  ✅ net_geometryが正しく生成されました")
            else:
                print(f"\n  ❌ net_geometryが生成されませんでした")
                return False
            
            # クリーンアップ
            await session.execute(delete(SpatialColumn).where(SpatialColumn.project_id == project_id))
            await session.execute(delete(SpatialWall).where(SpatialWall.project_id == project_id))
            await session.commit()
            
            print("\n✅ SpatialCalculatorテスト成功")
            return volume_ok and formwork_ok and calculated_wall.deduction_area_sqm > 0
            
    except Exception as e:
        print(f"❌ SpatialCalculatorテスト失敗: {e}")
        import traceback
        traceback.print_exc()
        return False


async def main():
    """メイン実行"""
    print("\n🚀 空間データAPIとSpatialCalculatorの包括的テスト開始\n")
    
    results = []
    
    # テスト1: データベース接続
    results.append(await test_database_connection())
    
    # テスト2: テーブルスキーマ
    results.append(await test_spatial_table_schema())
    
    # テスト3: 柱の作成（CRUD）
    results.append(await test_create_spatial_column())
    
    # テスト4: SpatialCalculator
    results.append(await test_spatial_calculator())
    
    # 結果サマリー
    print("\n" + "=" * 60)
    print("テスト結果サマリー")
    print("=" * 60)
    
    total_tests = len(results)
    passed_tests = sum(results)
    
    print(f"総テスト数: {total_tests}")
    print(f"成功: {passed_tests}")
    print(f"失敗: {total_tests - passed_tests}")
    
    if all(results):
        print("\n🎉 全てのテストが成功しました！")
        print("\nPhase 1-2の実装が正しく動作しています:")
        print("  ✅ PostGIS統合")
        print("  ✅ 空間データモデル")
        print("  ✅ 建築的ブール演算")
        print("  ✅ 型枠面積算出")
        return 0
    else:
        print("\n⚠️ 一部のテストが失敗しました")
        return 1


if __name__ == "__main__":
    exit_code = asyncio.run(main())
    sys.exit(exit_code)
