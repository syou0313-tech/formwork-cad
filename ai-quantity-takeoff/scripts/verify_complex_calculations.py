"""
複雑なテストケースの検証スクリプト
pytestを使わず、直接実行可能
"""
import asyncio
import sys
from uuid import uuid4
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession

# パスを追加
sys.path.insert(0, '/app')

from app.models.spatial import SpatialColumn, SpatialWall
from app.services.spatial_calculator import SpatialCalculator
from tests.fixtures.complex_geometries import (
    OVERLAPPING_COLUMNS,
    EXPECTED_OVERLAPPING_COLUMNS,
    WALL_COLUMN_INTERSECTION,
    EXPECTED_WALL_COLUMN_INTERSECTION,
    L_SHAPED_COLUMN,
    EXPECTED_L_SHAPED_COLUMN,
)

# データベース接続
DATABASE_URL = "postgresql+asyncpg://postgres:postgres@db:5432/formwork_db"


async def test_overlapping_columns():
    """シナリオ1: 重なり合う柱の型枠計算"""
    print("\n" + "="*60)
    print("テスト1: 重なり合う柱の型枠計算")
    print("="*60)
    
    engine = create_async_engine(DATABASE_URL)
    async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    
    async with async_session() as session:
        project_id = uuid4()
        
        # 2本の重なり合う柱を作成
        columns = []
        for col_data in OVERLAPPING_COLUMNS:
            column = SpatialColumn(
                project_id=project_id,
                geometry=col_data["geometry"],
                width_mm=col_data["width_mm"],
                depth_mm=col_data["depth_mm"],
                height_mm=col_data["height_mm"],
                column_type_name=col_data["column_type_name"]
            )
            session.add(column)
            columns.append(column)
        
        await session.commit()
        
        # 型枠計算を実行
        calculator = SpatialCalculator(session, {})
        await calculator.calculate_net_geometries(project_id)
        
        # 結果を検証
        for col in columns:
            await session.refresh(col)
        
        # 総体積の検証
        total_volume = sum(col.net_volume_m3 or 0 for col in columns)
        expected_volume = EXPECTED_OVERLAPPING_COLUMNS["total_volume_m3"]
        
        print(f"\n総体積:")
        print(f"  実際: {total_volume:.3f} m³")
        print(f"  期待: {expected_volume:.3f} m³")
        print(f"  誤差: {abs(total_volume - expected_volume):.3f} m³")
        
        # 型枠面積の検証
        total_formwork = sum(col.formwork_area_sqm or 0 for col in columns)
        expected_formwork = EXPECTED_OVERLAPPING_COLUMNS["total_formwork_sqm"]
        
        print(f"\n総型枠面積:")
        print(f"  実際: {total_formwork:.2f} ㎡")
        print(f"  期待: {expected_formwork:.2f} ㎡")
        print(f"  誤差: {abs(total_formwork - expected_formwork):.2f} ㎡")
        
        # 判定
        volume_ok = abs(total_volume - expected_volume) < 0.01
        formwork_ok = abs(total_formwork - expected_formwork) < 0.1
        
        if volume_ok and formwork_ok:
            print("\n✅ テスト1: 成功")
            return True
        else:
            print("\n❌ テスト1: 失敗")
            if not volume_ok:
                print(f"  - 体積の誤差が大きすぎます")
            if not formwork_ok:
                print(f"  - 型枠面積の誤差が大きすぎます")
            return False


async def test_wall_column_intersection():
    """シナリオ2: 壁と柱の交差計算"""
    print("\n" + "="*60)
    print("テスト2: 壁と柱の交差計算")
    print("="*60)
    
    engine = create_async_engine(DATABASE_URL)
    async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    
    async with async_session() as session:
        project_id = uuid4()
        
        # 柱を作成
        col_data = WALL_COLUMN_INTERSECTION["column"]
        column = SpatialColumn(
            project_id=project_id,
            geometry=col_data["geometry"],
            width_mm=col_data["width_mm"],
            depth_mm=col_data["depth_mm"],
            height_mm=col_data["height_mm"],
            column_type_name=col_data["column_type_name"]
        )
        session.add(column)
        
        # 壁を作成
        wall_data = WALL_COLUMN_INTERSECTION["wall"]
        wall = SpatialWall(
            project_id=project_id,
            geometry=wall_data["geometry"],
            thickness_mm=wall_data["thickness_mm"],
            height_mm=wall_data["height_mm"],
            wall_type_name=wall_data["wall_type_name"]
        )
        session.add(wall)
        
        await session.commit()
        
        # 型枠計算を実行
        calculator = SpatialCalculator(session, {})
        await calculator.calculate_net_geometries(project_id)
        
        # 結果を検証
        await session.refresh(column)
        await session.refresh(wall)
        
        expected = EXPECTED_WALL_COLUMN_INTERSECTION
        
        print(f"\n柱の型枠面積:")
        print(f"  実際: {column.formwork_area_sqm:.2f} ㎡")
        print(f"  期待: {expected['column_formwork_sqm']:.2f} ㎡")
        
        print(f"\n壁の控除面積:")
        print(f"  実際: {wall.deduction_area_sqm or 0:.2f} ㎡")
        print(f"  期待: {expected['wall_deduction_area_sqm']:.2f} ㎡")
        
        print(f"\n壁の正味型枠面積:")
        print(f"  実際: {wall.formwork_area_sqm:.2f} ㎡")
        print(f"  期待: {expected['wall_net_formwork_sqm']:.2f} ㎡")
        
        # 判定
        column_ok = abs(column.formwork_area_sqm - expected['column_formwork_sqm']) < 0.1
        wall_ok = abs(wall.formwork_area_sqm - expected['wall_net_formwork_sqm']) < 0.1
        
        if column_ok and wall_ok:
            print("\n✅ テスト2: 成功")
            return True
        else:
            print("\n❌ テスト2: 失敗")
            return False


async def test_l_shaped_column():
    """シナリオ4: L字型の柱"""
    print("\n" + "="*60)
    print("テスト3: L字型の柱")
    print("="*60)
    
    engine = create_async_engine(DATABASE_URL)
    async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    
    async with async_session() as session:
        project_id = uuid4()
        
        # L字型の柱を作成
        column = SpatialColumn(
            project_id=project_id,
            geometry=L_SHAPED_COLUMN["geometry"],
            width_mm=L_SHAPED_COLUMN["width_mm"],
            depth_mm=L_SHAPED_COLUMN["depth_mm"],
            height_mm=L_SHAPED_COLUMN["height_mm"],
            column_type_name=L_SHAPED_COLUMN["column_type_name"]
        )
        session.add(column)
        
        await session.commit()
        
        # 型枠計算を実行
        calculator = SpatialCalculator(session, {})
        await calculator.calculate_net_geometries(project_id)
        
        # 結果を検証
        await session.refresh(column)
        
        expected = EXPECTED_L_SHAPED_COLUMN
        
        print(f"\n体積:")
        print(f"  実際: {column.net_volume_m3:.3f} m³")
        print(f"  期待: {expected['volume_m3']:.3f} m³")
        
        print(f"\n型枠面積:")
        print(f"  実際: {column.formwork_area_sqm:.2f} ㎡")
        print(f"  期待: {expected['formwork_sqm']:.2f} ㎡")
        
        # 判定
        volume_ok = abs(column.net_volume_m3 - expected['volume_m3']) < 0.01
        formwork_ok = abs(column.formwork_area_sqm - expected['formwork_sqm']) < 0.1
        
        if volume_ok and formwork_ok:
            print("\n✅ テスト3: 成功")
            return True
        else:
            print("\n❌ テスト3: 失敗")
            return False


async def main():
    """全テストを実行"""
    print("\n" + "="*60)
    print("複雑なテストケースの検証")
    print("="*60)
    
    results = []
    
    try:
        results.append(await test_overlapping_columns())
    except Exception as e:
        print(f"\n❌ テスト1でエラー: {e}")
        import traceback
        traceback.print_exc()
        results.append(False)
    
    try:
        results.append(await test_wall_column_intersection())
    except Exception as e:
        print(f"\n❌ テスト2でエラー: {e}")
        import traceback
        traceback.print_exc()
        results.append(False)
    
    try:
        results.append(await test_l_shaped_column())
    except Exception as e:
        print(f"\n❌ テスト3でエラー: {e}")
        import traceback
        traceback.print_exc()
        results.append(False)
    
    # 最終結果
    print("\n" + "="*60)
    print("最終結果")
    print("="*60)
    passed = sum(results)
    total = len(results)
    print(f"\n成功: {passed}/{total}")
    
    if passed == total:
        print("\n🎉 全てのテストが成功しました！")
        return 0
    else:
        print(f"\n⚠️ {total - passed}個のテストが失敗しました")
        return 1


if __name__ == "__main__":
    exit_code = asyncio.run(main())
    sys.exit(exit_code)
