
import asyncio
import uuid
import shapely.wkt
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

# 翔理論: ルール 9.1 検証スクリプト
# 1. 壁を作成
# 2. 0.5m²超の開口部 (1.0m x 1.0m = 1.0m²) を追加 -> 控除されるべき
# 3. 0.5m²以下の開口部 (0.5m x 0.4m = 0.20m²) を追加 -> 控除されない（足し戻される）べき
# 4. 小口 (Koguchi) が除外されていることを確認

DB_URL = "postgresql+asyncpg://postgres:postgres@localhost:5432/formwork_db"

async def verify():
    engine = create_async_engine(DB_URL)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    
    from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2, CalculationMode

    async with async_session() as db:
        project_id = uuid.uuid4()
        floor_id = uuid.uuid4()
        
        # テーブル作成（存在しない場合）
        await db.execute(text("CREATE TABLE IF NOT EXISTS projects (id UUID PRIMARY KEY, name TEXT)"))
        await db.execute(text("CREATE TABLE IF NOT EXISTS floors (id UUID PRIMARY KEY, project_id UUID REFERENCES projects(id), name TEXT, elevation FLOAT)"))
        await db.execute(text("""
            CREATE TABLE IF NOT EXISTS members (
                id UUID PRIMARY KEY, floor_id UUID REFERENCES floors(id), name TEXT, type TEXT, 
                pos_x FLOAT, pos_y FLOAT, pos_z FLOAT, width FLOAT, depth FLOAT, height FLOAT,
                geometry geometry, solid_geometry geometry, net_geometry geometry,
                formwork_area_sfcgal FLOAT, integrity_status TEXT, integrity_message TEXT
            )
        """))
        await db.execute(text("""
            CREATE TABLE IF NOT EXISTS openings (
                id UUID PRIMARY KEY, member_id UUID REFERENCES members(id), name TEXT, 
                width FLOAT, height FLOAT, pos_x FLOAT, pos_z FLOAT, geometry_wkt TEXT
            )
        """))
        await db.commit()
        
        # クリーンアップ
        await db.execute(text("DELETE FROM openings"))
        await db.execute(text("DELETE FROM members"))
        await db.execute(text("DELETE FROM floors"))
        await db.execute(text("DELETE FROM projects"))
        await db.commit()
        
        # 準備
        await db.execute(text("INSERT INTO projects (id, name) VALUES (:id, 'Rule 9.1 Test')"), {"id": project_id})
        await db.execute(text("INSERT INTO floors (id, project_id, name, elevation) VALUES (:id, :pid, '1F', 0)"), {"id": floor_id, "pid": project_id})
        
        # 1. 壁 (5.0m x 3.0m x 0.2m)
        # 中心 (2.5, 0), 厚み 0.2 -> Y: -0.1 to 0.1
        wall_id = uuid.uuid4()
        await db.execute(text("""
            INSERT INTO members (id, floor_id, name, type, pos_x, pos_y, pos_z, width, depth, height)
            VALUES (:id, :fid, 'Test Wall', 'WAL', 2.5, 0, 0, 5.0, 0.2, 3.0)
        """), {"id": wall_id, "fid": floor_id})
        
        # 2. 大開口 (1.0m x 1.0m = 1.0m²) -> 控除対象
        # 位置: X=1.0, Z=1.0 (壁の中)
        opn_big_id = uuid.uuid4()
        big_wkt = "POLYGON((0.5 -0.15, 1.5 -0.15, 1.5 0.15, 0.5 0.15, 0.5 -0.15))" # 3D的に貫通するように厚みを持たせる
        # 注: Service側で 2D WKT を 3D 化する処理があるはずだが、現在は WKT をそのまま ST_GeomFromText している
        # 実際には壁の平面に配置されるはず。
        await db.execute(text("""
            INSERT INTO openings (id, member_id, name, width, height, pos_x, pos_z, geometry_wkt)
            VALUES (:id, :mid, 'Big Opn', 1.0, 1.0, 1.0, 1.0, :wkt)
        """), {"id": opn_big_id, "mid": wall_id, "wkt": "POLYGON((0.5 0.5, 1.5 0.5, 1.5 1.5, 0.5 1.5, 0.5 0.5))"})

        # 3. 小開口 (0.5m x 0.4m = 0.2m²) -> 控除除外 (無視ルール)
        # 位置: X=3.5, Z=1.0
        opn_small_id = uuid.uuid4()
        await db.execute(text("""
            INSERT INTO openings (id, member_id, name, width, height, pos_x, pos_z, geometry_wkt)
            VALUES (:id, :mid, 'Small Opn', 0.5, 0.4, 3.5, 1.0, :wkt)
        """), {"id": opn_small_id, "mid": wall_id, "wkt": "POLYGON((3.25 0.8, 3.75 0.8, 3.75 1.2, 3.25 1.2, 3.25 0.8))"})
        
        await db.commit()
        
        # 地形生成
        await SpatialCalculationServiceV2.generate_polygons_from_params(db, project_id)
        await SpatialCalculationServiceV2.generate_solids(db, project_id)
        
        # Net計算 (開口部の減算を含む)
        await SpatialCalculationServiceV2.calculate_net_geometries_optimized(db, project_id)
        
        # 型枠面積計算 (Standard)
        areas = await SpatialCalculationServiceV2.compute_formwork_areas(db, project_id, mode=CalculationMode.STANDARD)
        wall_area = areas.get(wall_id)
        
        print("\n=== Rule 9.1 Verification Results ===")
        print(f"Wall Formwork Area (Standard): {wall_area} m²")
        
        # 理論値計算:
        # 正面面積: 5.0 * 3.0 = 15.0
        # 背面面積: 5.0 * 3.0 = 15.0
        # 合計: 30.0 (天端と底面は WAL ルールで除外されるはず。側面も他部材がなければ計上されるが、今回は側面も 3.0x0.2 x 2 = 1.2 も入る?)
        # 
        # 開口部減算:
        # 大開口 (1.0m²): 両面で 2.0m² 減算。
        # 小開口 (0.2m²): 両面で 0.4m² 減算されるが、Standardモードでは足し戻される -> 実質減算なし。
        # 小口 (Koguchi): 
        #   大開口小口 (1.0x0.2 x 4 = 0.8) -> 除外
        #   小開口小口 (0.5x0.2x2 + 0.4x0.2x2 = 0.36) -> 除外
        #
        # 計算結果の期待値 (天端/底面/側面含まず): 30.0 - 2.0 = 28.0
        # 側面 (3.0 x 0.2 x 2 = 1.2) も入るなら: 28.0 + 1.2 = 29.2
        
        if wall_area is not None:
            if 27.0 < wall_area < 31.0:
                print("✅ Wall area is in expected range.")
            else:
                print("❌ Wall area is outside expected range!")

        # Netモードでも確認
        net_areas = await SpatialCalculationServiceV2.compute_formwork_areas(db, project_id, mode=CalculationMode.NET)
        wall_net_area = net_areas.get(wall_id)
        print(f"Wall Formwork Area (Net): {wall_net_area} m²")
        # Netでは小開口 (0.2m²) も控除されるはず: 28.0 - 0.4 = 27.6 (または 29.2 - 0.4 = 28.8)
        
        diff = wall_area - wall_net_area
        print(f"Difference (Standard - Net): {diff:.2f} m²")
        if abs(diff - 0.4) < 0.01:
            print("✅ Rule 9.1 (Small Opening Ignore) correctly applied (+0.40m² added back)")
        else:
            print(f"❌ Rule 9.1 failed. Expected 0.40m² difference, got {diff:.2f}m²")

if __name__ == "__main__":
    asyncio.run(verify())
