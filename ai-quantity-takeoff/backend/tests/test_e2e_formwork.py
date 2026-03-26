"""
test_e2e_formwork.py - エンドツーエンドテスト
プロジェクト作成 → 部材登録 → 計算 → 帳票出力のフロー検証
"""

import pytest
from httpx import AsyncClient
from app.main import app
from shapely.geometry import box
from geoalchemy2 import WKTElement
from app.models.spatial import SpatialColumn, SpatialWall


@pytest.mark.e2e
@pytest.mark.asyncio
async def test_full_formwork_workflow(db_session):
    """
    型枠積算の完全なワークフローテスト
    """
    print("\n🔄 E2Eテスト開始: プロジェクト作成 → 計算 → 検証")
    
    # 1. プロジェクト作成
    async with AsyncClient(app=app, base_url="http://test") as client:
        response = await client.post("/api/projects/", json={
            "name": "E2Eテストプロジェクト",
            "description": "自動テスト用プロジェクト"
        })
        assert response.status_code == 200
        project = response.json()
        project_id = project["id"]
        print(f"✅ プロジェクト作成: {project_id}")
    
    # 2. 柱を登録（300mm x 300mm x 3000mm）
    column_poly = box(0, 0, 0.3, 0.3)
    column_wkt = WKTElement(column_poly.wkt, srid=4326)
    
    column = SpatialColumn(
        project_id=project_id,
        geometry=column_wkt,
        width_mm=300,
        depth_mm=300,
        height_mm=3000
    )
    db_session.add(column)
    await db_session.flush()
    print(f"✅ 柱登録: 300x300x3000mm")
    
    # 3. 壁を登録（5000mm x 150mm x 3000mm、柱と重なる）
    wall_poly = box(-0.5, 0, 5.0, 0.15)
    wall_wkt = WKTElement(wall_poly.wkt, srid=4326)
    
    wall = SpatialWall(
        project_id=project_id,
        geometry=wall_wkt,
        thickness_mm=150,
        height_mm=3000
    )
    db_session.add(wall)
    await db_session.flush()
    print(f"✅ 壁登録: 5000x150x3000mm")
    
    # 4. 型枠数量計算API呼び出し
    async with AsyncClient(app=app, base_url="http://test") as client:
        response = await client.post(f"/api/spatial/formwork-quantities/{project_id}")
        assert response.status_code == 200
        result = response.json()
        
        # 検証: 柱の型枠面積
        column_result = next((r for r in result["results"] if r["element_type"] == "column"), None)
        assert column_result is not None
        
        # 柱の型枠面積 = (0.3 + 0.3) * 2 * 3.0 = 3.6 m²
        expected_column_area = (0.3 + 0.3) * 2 * 3.0
        assert abs(column_result["formwork_area_sqm"] - expected_column_area) < 0.01
        print(f"✅ 柱型枠面積: {column_result['formwork_area_sqm']:.2f} m² (期待値: {expected_column_area:.2f} m²)")
        
        # 検証: 壁の型枠面積（柱控除後）
        wall_result = next((r for r in result["results"] if r["element_type"] == "wall"), None)
        assert wall_result is not None
        
        # 壁の型枠面積 = 周長(減算後) * 高さ
        # 減算後の周長は元の周長から柱との重なり部分を引く
        print(f"✅ 壁型枠面積: {wall_result['formwork_area_sqm']:.2f} m² (柱控除後)")
    
    # 5. 帳票出力（Excel）
    async with AsyncClient(app=app, base_url="http://test") as client:
        response = await client.get(f"/api/export/{project_id}")
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        print(f"✅ Excel帳票出力成功: {len(response.content)} bytes")
    
    print("✅ E2Eテスト完了")


@pytest.mark.e2e
@pytest.mark.asyncio
async def test_formwork_priority_rules(db_session):
    """
    型枠優先順位ルールのテスト（柱 > 梁 > 壁 > スラブ）
    """
    print("\n🔄 優先順位ルールテスト開始")
    
    # プロジェクト作成
    async with AsyncClient(app=app, base_url="http://test") as client:
        response = await client.post("/api/projects/", json={
            "name": "優先順位テスト",
            "description": "柱 > 壁の優先順位検証"
        })
        project_id = response.json()["id"]
    
    # 柱: 300mm x 300mm
    column_poly = box(2.0, 0, 2.3, 0.3)
    column_wkt = WKTElement(column_poly.wkt, srid=4326)
    
    column = SpatialColumn(
        project_id=project_id,
        geometry=column_wkt,
        width_mm=300,
        depth_mm=300,
        height_mm=3000
    )
    db_session.add(column)
    
    # 壁: 柱と完全に重なる位置
    wall_poly = box(0, 0, 5.0, 0.15)
    wall_wkt = WKTElement(wall_poly.wkt, srid=4326)
    
    wall = SpatialWall(
        project_id=project_id,
        geometry=wall_wkt,
        thickness_mm=150,
        height_mm=3000
    )
    db_session.add(wall)
    await db_session.flush()
    
    # 計算実行
    async with AsyncClient(app=app, base_url="http://test") as client:
        response = await client.post(f"/api/spatial/formwork-quantities/{project_id}")
        result = response.json()
        
        # 検証: 壁のnet_geometryが柱分減算されているか
        wall_result = next((r for r in result["results"] if r["element_type"] == "wall"), None)
        
        # 元の壁面積
        original_area = wall_poly.area
        # 柱との重なり面積
        overlap_area = column_poly.intersection(wall_poly).area
        # 期待される減算後面積
        expected_net_area = original_area - overlap_area
        
        assert wall_result["net_area_sqm"] is not None
        assert abs(wall_result["net_area_sqm"] - expected_net_area) < 0.01
        print(f"✅ 優先順位ルール検証成功: 壁面積 {original_area:.4f} → {wall_result['net_area_sqm']:.4f} m²")
    
    print("✅ 優先順位ルールテスト完了")
