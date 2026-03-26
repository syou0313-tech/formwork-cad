"""
Phase 2検証テストスクリプト
建築的ブール演算と型枠数量計算の動作確認
"""
import asyncio
import sys
sys.path.insert(0, '/app')

from app.db.database import async_session_maker
from app.models.spatial import SpatialColumn, SpatialBeam, SpatialWall, SpatialSlab
from app.services.spatial_calculator import SpatialCalculator
from geoalchemy2.shape import from_shape
from shapely.geometry import Polygon


async def test_spatial_calculator():
    """建築的ブール演算のテスト"""
    print("=" * 60)
    print("Phase 2: 建築的ブール演算テスト")
    print("=" * 60)
    
    async with async_session_maker() as session:
        # テストプロジェクトID
        project_id = "test_phase2_001"
        
        # 既存データをクリア
        from sqlalchemy import delete
        await session.execute(delete(SpatialColumn).where(SpatialColumn.project_id == project_id))
        await session.execute(delete(SpatialBeam).where(SpatialBeam.project_id == project_id))
        await session.execute(delete(SpatialWall).where(SpatialWall.project_id == project_id))
        await session.execute(delete(SpatialSlab).where(SpatialSlab.project_id == project_id))
        await session.commit()
        
        print("\n1. テストデータ作成:")
        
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
        print(f"  ✅ 柱を作成: 300mm × 300mm × 3000mm")
        
        # 壁を作成（柱と重なる）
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
        print(f"  ✅ 壁を作成: 2000mm × 150mm × 3000mm（柱と交差）")
        
        await session.commit()
        
        # 2. 建築的ブール演算を実行
        print("\n2. 建築的ブール演算を実行:")
        calculator = SpatialCalculator(session)
        
        results = await calculator.calculate_net_geometries(project_id)
        
        print(f"  ✅ 計算完了: {results}")
        
        # 3. 結果を検証
        print("\n3. 計算結果の検証:")
        
        # 柱の結果を取得
        from sqlalchemy import select
        stmt = select(SpatialColumn).where(SpatialColumn.project_id == project_id)
        result = await session.execute(stmt)
        calculated_column = result.scalar_one()
        
        print(f"\n  【柱の計算結果】")
        print(f"    - 総体積: {calculated_column.gross_volume_m3:.4f} m³")
        print(f"    - 正味体積: {calculated_column.net_volume_m3:.4f} m³")
        print(f"    - 型枠面積: {calculated_column.formwork_area_sqm:.4f} m²")
        
        # 期待値: 0.3m × 0.3m × 3.0m = 0.27 m³
        # 型枠面積: (0.3 + 0.3) * 2 * 3.0 = 3.6 m²
        expected_volume = 0.27
        expected_formwork = 3.6
        
        volume_ok = abs(calculated_column.net_volume_m3 - expected_volume) < 0.01
        formwork_ok = abs(calculated_column.formwork_area_sqm - expected_formwork) < 0.1
        
        if volume_ok and formwork_ok:
            print(f"    ✅ 柱の計算が正確です")
        else:
            print(f"    ⚠️ 柱の計算に誤差があります")
            print(f"       期待値: 体積={expected_volume} m³, 型枠={expected_formwork} m²")
        
        # 壁の結果を取得
        stmt = select(SpatialWall).where(SpatialWall.project_id == project_id)
        result = await session.execute(stmt)
        calculated_wall = result.scalar_one()
        
        print(f"\n  【壁の計算結果】")
        print(f"    - 総面積: {calculated_wall.gross_area_sqm:.4f} m²")
        print(f"    - 控除面積: {calculated_wall.deduction_area_sqm:.4f} m²")
        print(f"    - 正味面積: {calculated_wall.net_area_sqm:.4f} m²")
        print(f"    - 型枠面積: {calculated_wall.formwork_area_sqm:.4f} m²")
        
        # 控除が発生しているか確認
        if calculated_wall.deduction_area_sqm > 0:
            print(f"    ✅ 柱による控除が正しく計算されました")
        else:
            print(f"    ⚠️ 控除が計算されていません")
        
        # 4. トポロジー整合性の確認
        print("\n4. トポロジー整合性の確認:")
        
        if calculated_column.net_geometry is not None:
            print(f"    ✅ 柱のnet_geometryが生成されました")
        else:
            print(f"    ❌ 柱のnet_geometryが生成されませんでした")
        
        if calculated_wall.net_geometry is not None:
            print(f"    ✅ 壁のnet_geometryが生成されました")
        else:
            print(f"    ❌ 壁のnet_geometryが生成されませんでした")
        
        # クリーンアップ
        await session.execute(delete(SpatialColumn).where(SpatialColumn.project_id == project_id))
        await session.execute(delete(SpatialWall).where(SpatialWall.project_id == project_id))
        await session.commit()
        
        print("\n" + "=" * 60)
        print("検証完了")
        print("=" * 60)
        
        return volume_ok and formwork_ok and calculated_wall.deduction_area_sqm > 0


async def main():
    """メイン実行"""
    print("\n🚀 Phase 2: 建築的ブール演算による高精度計算ロジック検証\n")
    
    try:
        success = await test_spatial_calculator()
        
        if success:
            print("\n🎉 Phase 2の実装が正しく動作しています！")
            return 0
        else:
            print("\n⚠️ 一部の検証が失敗しました")
            return 1
    except Exception as e:
        print(f"\n❌ エラーが発生しました: {e}")
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    exit_code = asyncio.run(main())
    sys.exit(exit_code)
