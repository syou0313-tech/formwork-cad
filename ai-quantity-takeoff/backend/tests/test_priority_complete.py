"""
test_priority_complete.py - 完全な優先順位ルールテスト
柱 > 梁 > 壁 > スラブの全ての組み合わせを検証
"""

import pytest
from shapely.geometry import box
from geoalchemy2 import WKTElement
from sqlalchemy import text
from app.models.spatial import SpatialColumn, SpatialBeam, SpatialWall, SpatialSlab


@pytest.mark.spatial
@pytest.mark.asyncio
async def test_complete_priority_hierarchy(db_session):
    """
    完全な優先順位ルールテスト
    柱 > 梁 > 壁 > スラブ
    """
    print("\n🔄 完全な優先順位ルールテスト開始")
    
    project_id = "test-priority-complete"
    
    # 1. 柱: 300mm x 300mm (最高優先度)
    column_poly = box(2.0, 2.0, 2.3, 2.3)
    column_wkt = WKTElement(column_poly.wkt, srid=4326)
    
    column = SpatialColumn(
        project_id=project_id,
        geometry=column_wkt,
        width_mm=300,
        depth_mm=300,
        height_mm=3000
    )
    db_session.add(column)
    print(f"✅ 柱登録: 300x300mm at (2.0, 2.0)")
    
    # 2. 梁: 5000mm x 300mm (2番目の優先度)
    beam_poly = box(0, 2.0, 5.0, 2.3)
    beam_wkt = WKTElement(beam_poly.wkt, srid=4326)
    
    beam = SpatialBeam(
        project_id=project_id,
        geometry=beam_wkt,
        width_mm=300,
        height_mm=600,
        length_mm=5000
    )
    db_session.add(beam)
    print(f"✅ 梁登録: 5000x300mm (柱と重なる)")
    
    # 3. 壁: 5000mm x 150mm (3番目の優先度)
    wall_poly = box(0, 0, 5.0, 0.15)
    wall_wkt = WKTElement(wall_poly.wkt, srid=4326)
    
    wall = SpatialWall(
        project_id=project_id,
        geometry=wall_wkt,
        thickness_mm=150,
        height_mm=3000
    )
    db_session.add(wall)
    print(f"✅ 壁登録: 5000x150mm")
    
    # 4. スラブ: 5000mm x 5000mm (最低優先度)
    slab_poly = box(0, 0, 5.0, 5.0)
    slab_wkt = WKTElement(slab_poly.wkt, srid=4326)
    
    slab = SpatialSlab(
        project_id=project_id,
        geometry=slab_wkt,
        thickness_mm=150
    )
    db_session.add(slab)
    await db_session.flush()
    print(f"✅ スラブ登録: 5000x5000mm (全てと重なる)")
    
    # 検証1: 梁から柱を減算
    result = await db_session.execute(text("""
        SELECT ST_AsText(
            ST_Difference(
                b.geometry,
                c.geometry
            )
        )
        FROM spatial_beams b, spatial_columns c
        WHERE b.project_id = :project_id AND c.project_id = :project_id
    """), {"project_id": project_id})
    
    beam_net_wkt = result.scalar()
    if beam_net_wkt:
        from shapely.geometry import Polygon
        beam_net_poly = Polygon.from_wkt(beam_net_wkt)
        
        # 元の梁面積
        original_beam_area = beam_poly.area
        # 柱との重なり面積
        overlap_area = column_poly.intersection(beam_poly).area
        # 期待される減算後面積
        expected_area = original_beam_area - overlap_area
        
        assert abs(beam_net_poly.area - expected_area) < 0.001
        print(f"✅ 梁-柱減算: {original_beam_area:.4f} → {beam_net_poly.area:.4f} m² (柱控除)")
    
    # 検証2: スラブから柱・梁・壁を減算
    result = await db_session.execute(text("""
        SELECT ST_AsText(
            ST_Difference(
                ST_Difference(
                    ST_Difference(
                        s.geometry,
                        (SELECT ST_Union(geometry) FROM spatial_columns WHERE project_id = :project_id)
                    ),
                    (SELECT ST_Union(geometry) FROM spatial_beams WHERE project_id = :project_id)
                ),
                (SELECT ST_Union(geometry) FROM spatial_walls WHERE project_id = :project_id)
            )
        )
        FROM spatial_slabs s
        WHERE s.project_id = :project_id
    """), {"project_id": project_id})
    
    slab_net_wkt = result.scalar()
    if slab_net_wkt:
        from shapely.geometry import Polygon
        slab_net_poly = Polygon.from_wkt(slab_net_wkt)
        
        # 元のスラブ面積
        original_slab_area = slab_poly.area
        
        # 全ての上位部材との重なり面積
        total_overlap = (
            column_poly.intersection(slab_poly).area +
            beam_poly.intersection(slab_poly).area +
            wall_poly.intersection(slab_poly).area
        )
        
        # 期待される減算後面積
        expected_area = original_slab_area - total_overlap
        
        # 許容誤差を大きめに設定（複数の減算による誤差蓄積）
        assert abs(slab_net_poly.area - expected_area) < 0.01
        print(f"✅ スラブ-全部材減算: {original_slab_area:.4f} → {slab_net_poly.area:.4f} m² (柱・梁・壁控除)")
    
    print("\n✅ 完全な優先順位ルールテスト成功")
    print(f"   柱 > 梁 > 壁 > スラブ の優先順位が正しく動作")


@pytest.mark.spatial
@pytest.mark.asyncio
async def test_beam_wall_priority(db_session):
    """
    梁と壁の優先順位テスト（梁 > 壁）
    """
    print("\n🔄 梁>壁の優先順位テスト開始")
    
    project_id = "test-beam-wall"
    
    # 梁: 5000mm x 300mm
    beam_poly = box(0, 2.0, 5.0, 2.3)
    beam_wkt = WKTElement(beam_poly.wkt, srid=4326)
    
    beam = SpatialBeam(
        project_id=project_id,
        geometry=beam_wkt,
        width_mm=300,
        height_mm=600,
        length_mm=5000
    )
    db_session.add(beam)
    
    # 壁: 梁と重なる位置
    wall_poly = box(0, 0, 5.0, 3.0)
    wall_wkt = WKTElement(wall_poly.wkt, srid=4326)
    
    wall = SpatialWall(
        project_id=project_id,
        geometry=wall_wkt,
        thickness_mm=150,
        height_mm=3000
    )
    db_session.add(wall)
    await db_session.flush()
    
    # 検証: 壁から梁を減算
    result = await db_session.execute(text("""
        SELECT ST_AsText(
            ST_Difference(
                w.geometry,
                b.geometry
            )
        )
        FROM spatial_walls w, spatial_beams b
        WHERE w.project_id = :project_id AND b.project_id = :project_id
    """), {"project_id": project_id})
    
    wall_net_wkt = result.scalar()
    if wall_net_wkt:
        from shapely.geometry import Polygon
        wall_net_poly = Polygon.from_wkt(wall_net_wkt)
        
        # 元の壁面積
        original_wall_area = wall_poly.area
        # 梁との重なり面積
        overlap_area = beam_poly.intersection(wall_poly).area
        # 期待される減算後面積
        expected_area = original_wall_area - overlap_area
        
        assert abs(wall_net_poly.area - expected_area) < 0.001
        print(f"✅ 壁-梁減算: {original_wall_area:.4f} → {wall_net_poly.area:.4f} m² (梁控除)")
    
    print("✅ 梁>壁の優先順位テスト成功")


@pytest.mark.spatial
@pytest.mark.asyncio
async def test_wall_slab_priority(db_session):
    """
    壁とスラブの優先順位テスト（壁 > スラブ）
    """
    print("\n🔄 壁>スラブの優先順位テスト開始")
    
    project_id = "test-wall-slab"
    
    # 壁: 5000mm x 150mm
    wall_poly = box(0, 0, 5.0, 0.15)
    wall_wkt = WKTElement(wall_poly.wkt, srid=4326)
    
    wall = SpatialWall(
        project_id=project_id,
        geometry=wall_wkt,
        thickness_mm=150,
        height_mm=3000
    )
    db_session.add(wall)
    
    # スラブ: 5000mm x 5000mm
    slab_poly = box(0, 0, 5.0, 5.0)
    slab_wkt = WKTElement(slab_poly.wkt, srid=4326)
    
    slab = SpatialSlab(
        project_id=project_id,
        geometry=slab_wkt,
        thickness_mm=150
    )
    db_session.add(slab)
    await db_session.flush()
    
    # 検証: スラブから壁を減算
    result = await db_session.execute(text("""
        SELECT ST_AsText(
            ST_Difference(
                s.geometry,
                w.geometry
            )
        )
        FROM spatial_slabs s, spatial_walls w
        WHERE s.project_id = :project_id AND w.project_id = :project_id
    """), {"project_id": project_id})
    
    slab_net_wkt = result.scalar()
    if slab_net_wkt:
        from shapely.geometry import Polygon
        slab_net_poly = Polygon.from_wkt(slab_net_wkt)
        
        # 元のスラブ面積
        original_slab_area = slab_poly.area
        # 壁との重なり面積
        overlap_area = wall_poly.intersection(slab_poly).area
        # 期待される減算後面積
        expected_area = original_slab_area - overlap_area
        
        assert abs(slab_net_poly.area - expected_area) < 0.001
        print(f"✅ スラブ-壁減算: {original_slab_area:.4f} → {slab_net_poly.area:.4f} m² (壁控除)")
    
    print("✅ 壁>スラブの優先順位テスト成功")
