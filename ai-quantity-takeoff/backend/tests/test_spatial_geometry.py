"""
test_spatial_geometry.py - 空間ジオメトリテスト
Shapelyを使用した建築的ブール演算の検証
"""

import pytest
from shapely.geometry import Polygon, box
from shapely import set_precision
from geoalchemy2 import WKTElement
from sqlalchemy import text
from app.models.spatial import SpatialColumn, SpatialWall


@pytest.mark.spatial
@pytest.mark.asyncio
async def test_column_geometry_creation(db_session):
    """
    柱のジオメトリ作成テスト
    """
    # Shapelyで柱のポリゴンを作成（300mm x 300mm）
    column_poly = box(0, 0, 0.3, 0.3)
    
    # WKTElementに変換
    column_wkt = WKTElement(column_poly.wkt, srid=4326)
    
    # データベースに保存
    column = SpatialColumn(
        project_id="test-project-1",
        geometry=column_wkt,
        width_mm=300,
        depth_mm=300,
        height_mm=3000
    )
    
    db_session.add(column)
    await db_session.flush()
    
    # 検証: ジオメトリが正しく保存されたか
    result = await db_session.execute(
        text("SELECT ST_AsText(geometry) FROM spatial_columns WHERE id = :id"),
        {"id": column.id}
    )
    wkt = result.scalar()
    
    # 面積で比較（Shapely 2.0互換）
    saved_poly = Polygon.from_wkt(wkt)
    assert abs(saved_poly.area - column_poly.area) < 0.001
    print(f"✅ 柱ジオメトリ作成成功: {wkt}")


@pytest.mark.spatial
@pytest.mark.asyncio
async def test_boolean_subtraction(db_session):
    """
    建築的ブール演算テスト（壁から柱を減算）
    """
    # 柱: 300mm x 300mm
    column_poly = box(0, 0, 0.3, 0.3)
    column_wkt = WKTElement(column_poly.wkt, srid=4326)
    
    column = SpatialColumn(
        project_id="test-project-2",
        geometry=column_wkt,
        width_mm=300,
        depth_mm=300,
        height_mm=3000
    )
    db_session.add(column)
    await db_session.flush()
    
    # 壁: 5000mm x 150mm（柱と重なる）
    wall_poly = box(-0.5, 0, 5.0, 0.15)
    wall_wkt = WKTElement(wall_poly.wkt, srid=4326)
    
    wall = SpatialWall(
        project_id="test-project-2",
        geometry=wall_wkt,
        thickness_mm=150,
        height_mm=3000
    )
    db_session.add(wall)
    await db_session.flush()
    
    # PostGISでブール演算実行（壁 - 柱）
    result = await db_session.execute(text("""
        SELECT ST_AsText(
            ST_Difference(
                w.geometry,
                c.geometry
            )
        )
        FROM spatial_walls w, spatial_columns c
        WHERE w.id = :wall_id AND c.id = :column_id
    """), {"wall_id": wall.id, "column_id": column.id})
    
    net_wkt = result.scalar()
    net_poly = Polygon.from_wkt(net_wkt) if net_wkt else None
    
    # 検証: 減算後の面積が正しいか
    if net_poly:
        original_area = wall_poly.area
        subtracted_area = column_poly.intersection(wall_poly).area
        expected_area = original_area - subtracted_area
        
        assert abs(net_poly.area - expected_area) < 0.001
        print(f"✅ ブール演算成功: 元面積={original_area:.4f}, 減算後={net_poly.area:.4f}")
    else:
        pytest.fail("ブール演算結果がNULL")


@pytest.mark.spatial
@pytest.mark.asyncio
async def test_spatial_index_performance(db_session):
    """
    空間インデックスのパフォーマンステスト
    """
    # 複数の柱を作成
    for i in range(10):
        column_poly = box(i * 1.0, 0, i * 1.0 + 0.3, 0.3)
        column_wkt = WKTElement(column_poly.wkt, srid=4326)
        
        column = SpatialColumn(
            project_id="test-project-3",
            geometry=column_wkt,
            width_mm=300,
            depth_mm=300,
            height_mm=3000
        )
        db_session.add(column)
    
    await db_session.flush()
    
    # 空間クエリ実行（ST_Intersects）
    result = await db_session.execute(text("""
        SELECT COUNT(*)
        FROM spatial_columns
        WHERE ST_Intersects(
            geometry,
            ST_MakeEnvelope(0, 0, 5, 1, 4326)
        )
    """))
    
    count = result.scalar()
    assert count == 5  # 0-4の5本の柱が範囲内
    print(f"✅ 空間インデックスクエリ成功: {count}本の柱を検出")


@pytest.mark.spatial
def test_shapely_precision():
    """
    Shapely浮動小数点精度テスト
    """
    # 1mm精度のスナップ
    poly1 = box(0, 0, 1.0001, 1.0)
    poly2 = box(0, 0, 1.0, 1.0)
    
    # 1mm精度でスナップ
    from shapely import set_precision
    poly1_snapped = set_precision(poly1, 0.001)
    poly2_snapped = set_precision(poly2, 0.001)
    
    # 面積で比較（Shapely 2.0互換）
    assert abs(poly1_snapped.area - poly2_snapped.area) < 0.001
    print(f"✅ Shapely精度テスト成功: {poly1_snapped.area:.6f} m²")
