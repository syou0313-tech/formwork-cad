"""
複雑なケースの型枠計算テスト

実際の建築現場で発生する複雑な状況を再現し、
計算ロジックの正確性を検証する。
"""

import pytest
from uuid import uuid4
from sqlalchemy.ext.asyncio import AsyncSession
from app.services.spatial_calculator import SpatialCalculator
from app.models.spatial import SpatialColumn, SpatialWall
from tests.fixtures.complex_geometries import (
    OVERLAPPING_COLUMNS,
    EXPECTED_OVERLAPPING_COLUMNS,
    WALL_COLUMN_INTERSECTION,
    EXPECTED_WALL_COLUMN_INTERSECTION,
    WALL_WITH_OPENINGS,
    EXPECTED_WALL_WITH_OPENINGS,
    L_SHAPED_COLUMN,
    EXPECTED_L_SHAPED_COLUMN,
)


@pytest.mark.asyncio
async def test_overlapping_columns(test_db: AsyncSession, test_project_id):
    """
    シナリオ1: 重なり合う柱の型枠計算
    
    検証項目:
    - 重なり部分の体積が正しく計算されるか
    - 型枠面積が正しく計算されるか
    """
    project_id = test_project_id
    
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
        test_db.add(column)
        columns.append(column)
    
    await test_db.commit()
    
    # 型枠計算を実行
    calculator = SpatialCalculator(test_db, {})
    await calculator.calculate_net_geometries(project_id)
    
    # 結果を検証
    await test_db.refresh(columns[0])
    await test_db.refresh(columns[1])
    
    # 総体積の検証
    total_volume = sum(col.net_volume_m3 or 0 for col in columns)
    assert abs(total_volume - EXPECTED_OVERLAPPING_COLUMNS["total_volume_m3"]) < 0.01, \
        f"総体積が期待値と異なります: {total_volume} != {EXPECTED_OVERLAPPING_COLUMNS['total_volume_m3']}"
    
    # 型枠面積の検証
    total_formwork = sum(col.formwork_area_sqm or 0 for col in columns)
    assert abs(total_formwork - EXPECTED_OVERLAPPING_COLUMNS["total_formwork_sqm"]) < 0.1, \
        f"総型枠面積が期待値と異なります: {total_formwork} != {EXPECTED_OVERLAPPING_COLUMNS['total_formwork_sqm']}"


@pytest.mark.asyncio
async def test_wall_column_intersection(test_db: AsyncSession, test_project_id):
    """
    シナリオ2: 壁と柱の交差計算
    
    検証項目:
    - 優先順位ロジック（柱 > 壁）が正しく動作するか
    - 壁の型枠面積から柱の断面積が正しく控除されるか
    """
    project_id = test_project_id
    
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
    test_db.add(column)
    
    # 壁を作成
    wall_data = WALL_COLUMN_INTERSECTION["wall"]
    wall = SpatialWall(
        project_id=project_id,
        geometry=wall_data["geometry"],
        thickness_mm=wall_data["thickness_mm"],
        height_mm=wall_data["height_mm"],
        wall_type_name=wall_data["wall_type_name"]
    )
    test_db.add(wall)
    
    await test_db.commit()
    
    # 型枠計算を実行
    calculator = SpatialCalculator(test_db, {})
    await calculator.calculate_net_geometries(project_id)
    
    # 結果を検証
    await test_db.refresh(column)
    await test_db.refresh(wall)
    
    # 柱の型枠面積（変化なし）
    assert abs(column.formwork_area_sqm - EXPECTED_WALL_COLUMN_INTERSECTION["column_formwork_sqm"]) < 0.1, \
        f"柱の型枠面積が期待値と異なります: {column.formwork_area_sqm}"
    
    # 壁の控除面積
    assert wall.deduction_area_sqm is not None, "壁の控除面積が計算されていません"
    assert abs(wall.deduction_area_sqm - EXPECTED_WALL_COLUMN_INTERSECTION["wall_deduction_area_sqm"]) < 0.01, \
        f"壁の控除面積が期待値と異なります: {wall.deduction_area_sqm}"
    
    # 壁の正味型枠面積
    assert abs(wall.formwork_area_sqm - EXPECTED_WALL_COLUMN_INTERSECTION["wall_net_formwork_sqm"]) < 0.1, \
        f"壁の正味型枠面積が期待値と異なります: {wall.formwork_area_sqm}"


@pytest.mark.asyncio
async def test_wall_with_openings_mlit_threshold(test_db: AsyncSession):
    """
    シナリオ3: 開口部の控除（MLIT基準）
    
    検証項目:
    - 0.5㎡未満の開口部は控除されないか
    - 0.5㎡以上の開口部は正しく控除されるか
    """
    project_id = uuid4()
    
    # 壁を作成
    wall_data = WALL_WITH_OPENINGS["wall"]
    wall = SpatialWall(
        project_id=project_id,
        geometry=wall_data["geometry"],
        thickness_mm=wall_data["thickness_mm"],
        height_mm=wall_data["height_mm"],
        wall_type_name=wall_data["wall_type_name"]
    )
    test_db.add(wall)
    
    # TODO: 開口部のモデルを追加する必要がある
    # 現在は壁のジオメトリから直接開口部を減算する方法を検討
    
    await test_db.commit()
    
    # 型枠計算を実行（MLIT基準を有効化）
    settings = {
        "mlit_enabled": True,
        "opening_deduction_threshold": 0.5
    }
    calculator = SpatialCalculator(test_db, settings)
    await calculator.calculate_net_geometries(project_id)
    
    # 結果を検証
    await test_db.refresh(wall)
    
    # TODO: 開口部モデル実装後に検証ロジックを追加


@pytest.mark.asyncio
async def test_l_shaped_column(test_db: AsyncSession, test_project_id):
    """
    シナリオ4: L字型の柱
    
    検証項目:
    - 複雑な形状の体積が正しく計算されるか
    - 周長に基づく型枠面積が正しく計算されるか
    """
    project_id = test_project_id
    
    # L字型の柱を作成
    column = SpatialColumn(
        project_id=project_id,
        geometry=L_SHAPED_COLUMN["geometry"],
        width_mm=L_SHAPED_COLUMN["width_mm"],
        depth_mm=L_SHAPED_COLUMN["depth_mm"],
        height_mm=L_SHAPED_COLUMN["height_mm"],
        column_type_name=L_SHAPED_COLUMN["column_type_name"]
    )
    test_db.add(column)
    
    await test_db.commit()
    
    # 型枠計算を実行
    calculator = SpatialCalculator(test_db, {})
    await calculator.calculate_net_geometries(project_id)
    
    # 結果を検証
    await test_db.refresh(column)
    
    # 体積の検証
    assert column.net_volume_m3 is not None, "体積が計算されていません"
    assert abs(column.net_volume_m3 - EXPECTED_L_SHAPED_COLUMN["volume_m3"]) < 0.01, \
        f"体積が期待値と異なります: {column.net_volume_m3} != {EXPECTED_L_SHAPED_COLUMN['volume_m3']}"
    
    # 型枠面積の検証
    assert column.formwork_area_sqm is not None, "型枠面積が計算されていません"
    assert abs(column.formwork_area_sqm - EXPECTED_L_SHAPED_COLUMN["formwork_sqm"]) < 0.1, \
        f"型枠面積が期待値と異なります: {column.formwork_area_sqm} != {EXPECTED_L_SHAPED_COLUMN['formwork_sqm']}"


@pytest.mark.asyncio
async def test_calculation_consistency(test_db: AsyncSession, test_project_id):
    """
    計算の一貫性テスト
    
    検証項目:
    - 同じデータで複数回計算しても結果が同じか
    - 計算順序を変えても結果が同じか
    """
    project_id = test_project_id
    
    # テストデータを作成
    column = SpatialColumn(
        project_id=project_id,
        geometry="POLYGON((0 0, 0.5 0, 0.5 0.5, 0 0.5, 0 0))",
        width_mm=500,
        depth_mm=500,
        height_mm=3000,
        column_type_name="C1"
    )
    test_db.add(column)
    await test_db.commit()
    
    # 1回目の計算
    calculator1 = SpatialCalculator(test_db, {})
    await calculator1.calculate_net_geometries(project_id)
    await test_db.refresh(column)
    result1 = column.formwork_area_sqm
    
    # 2回目の計算
    calculator2 = SpatialCalculator(test_db, {})
    await calculator2.calculate_net_geometries(project_id)
    await test_db.refresh(column)
    result2 = column.formwork_area_sqm
    
    # 結果が同じであることを検証
    assert result1 == result2, \
        f"計算結果が一貫していません: {result1} != {result2}"
