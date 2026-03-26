"""
型枠積算の正しいテストデータ作成スクリプト（PostGIS対応版）

プロの積算士の視点から、以下の原則に従う:
1. 柱 > 梁 > 壁 > スラブ の優先順位を考慮
2. ジオメトリは「芯」で入力し、重なりは自動計算（SpatialCalculator）に任せる
3. PostGIS Geometry型を使用
"""

import asyncio
import sys
import uuid
from typing import List

# パス設定
sys.path.insert(0, '/app')

from sqlalchemy import select, delete
from geoalchemy2 import WKTElement
from shapely.geometry import box, Polygon
from shapely import wkt

from app.db.database import async_session_maker
from app.models.application import Project
from app.models.spatial import SpatialColumn, SpatialBeam, SpatialWall, SpatialSlab

# プロジェクトID (固定)
PROJECT_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")
PROJECT_NAME = "Formwork Test Project (Auto-Generated)"

async def create_correct_test_data():
    """型枠積算に正しいテストデータをDBに直接投入"""
    
    async with async_session_maker() as session:
        print(f"🔄 Connecting to DB...")
        
        # 1. プロジェクトの確認・作成
        stmt = select(Project).where(Project.name == PROJECT_NAME)
        result = await session.execute(stmt)
        project = result.scalar_one_or_none()
        
        if not project:
            # 固定IDで作成を試みる（既存チェック）
            stmt = select(Project).where(Project.id == PROJECT_ID)
            result = await session.execute(stmt)
            existing_by_id = result.scalar_one_or_none()
            
            if existing_by_id:
                project = existing_by_id
                project.name = PROJECT_NAME
                print(f"ℹ️ Updated project name: {project.id}")
            else:
                project = Project(
                    id=PROJECT_ID,
                    name=PROJECT_NAME,
                    description="Automated Test Data for PostGIS Spatial Calculation",
                    status="active"
                )
                session.add(project)
                await session.flush()
                print(f"✅ Created new project: {project.id}")
        else:
            print(f"ℹ️ Using existing project: {project.id}")
            
        project_id = project.id
        
        # 2. 既存データのクリーニング
        await session.execute(delete(SpatialColumn).where(SpatialColumn.project_id == project_id))
        await session.execute(delete(SpatialBeam).where(SpatialBeam.project_id == project_id))
        await session.execute(delete(SpatialWall).where(SpatialWall.project_id == project_id))
        await session.execute(delete(SpatialSlab).where(SpatialSlab.project_id == project_id))
        await session.flush()
        print("🧹 Cleaned up existing spatial data")

        # === データ生成用ヘルパー ===
        def create_geom(shape):
            return WKTElement(shape.wkt, srid=4326)

        # 建物設定: 5m x 5m グリッド
        # 柱: 500x500
        # 梁: 300x600
        # 壁: 150厚
        # スラブ: 150厚
        
        # === 3. 柱 (Columns) ===
        # グリッド交点 (0,0), (5,0), (0,5), (5,5) に配置
        # 中心合わせ: +/- 0.25m
        col_w = 0.5
        col_h = 3.5  # 高さ3.5m
        offset = col_w / 2
        
        columns_data = [
            ((0, 0), "C1"),
            ((5, 0), "C1"),
            ((0, 5), "C2"),
            ((5, 5), "C2"),
        ]
        
        for (cx, cy), name in columns_data:
            # Shapely Box: minx, miny, maxx, maxy
            poly = box(cx - offset, cy - offset, cx + offset, cy + offset)
            
            col = SpatialColumn(
                project_id=project_id,
                geometry=create_geom(poly),
                width_mm=col_w * 1000,
                depth_mm=col_w * 1000,
                height_mm=col_h * 1000,
                column_type_name=name,
                layer="L2_CONFIRMED",
                status="confirmed"
            )
            session.add(col)
        
        print(f"✅ Added {len(columns_data)} Columns")

        # === 4. 梁 (Beams) ===
        # 柱間を繋ぐ (0,0)-(5,0), (0,0)-(0,5), ...
        # 優先順位ロジックにより、柱との重複は自動で引かれるため、芯々で入力する
        beam_w = 0.3
        beam_h = 0.6
        beam_offset = beam_w / 2
        
        # (Start, End) tuples
        beams_data = [
            ((0, 0), (5, 0), "G1"), # 南 (X軸)
            ((0, 5), (5, 5), "G1"), # 北 (X軸)
            ((0, 0), (0, 5), "G2"), # 西 (Y軸)
            ((5, 0), (5, 5), "G2"), # 東 (Y軸)
        ]
        
        for (sx, sy), (ex, ey), name in beams_data:
            # 矩形を作成（長手方向に応じてオフセット計算）
            if sx == ex: # Y軸方向
                poly = box(sx - beam_offset, min(sy, ey), sx + beam_offset, max(sy, ey))
                length = abs(ey - sy)
            else: # X軸方向
                poly = box(min(sx, ex), sy - beam_offset, max(sx, ex), sy + beam_offset)
                length = abs(ex - sx)
                
            beam = SpatialBeam(
                project_id=project_id,
                geometry=create_geom(poly),
                width_mm=beam_w * 1000,
                height_mm=beam_h * 1000,
                length_mm=length * 1000,
                beam_type_name=name,
                layer="L2_CONFIRMED",
                status="confirmed"
            )
            session.add(beam)
            
        print(f"✅ Added {len(beams_data)} Beams")

        # === 5. 壁 (Walls) ===
        # 南面と西面に壁配置
        # 柱・梁と重なるが、優先順位3位なので自動計算で減算される
        wall_t = 0.15
        wall_h = 3.5
        wall_offset = wall_t / 2
        
        walls_data = [
            ((0, 0), (5, 0), "W1"), # 南面 (柱C1-C1間)
            ((0, 0), (0, 5), "W1"), # 西面 (柱C1-C2間)
        ]
        
        for (sx, sy), (ex, ey), name in walls_data:
            if sx == ex: # Y軸
                poly = box(sx - wall_offset, min(sy, ey), sx + wall_offset, max(sy, ey))
            else: # X軸
                poly = box(min(sx, ex), sy - wall_offset, max(sx, ex), sy + wall_offset)
                
            wall = SpatialWall(
                project_id=project_id,
                geometry=create_geom(poly),
                thickness_mm=wall_t * 1000,
                height_mm=wall_h * 1000,
                wall_type_name=name,
                layer="L2_CONFIRMED",
                status="confirmed"
            )
            session.add(wall)
            
        print(f"✅ Added {len(walls_data)} Walls")

        # === 6. スラブ (Slab) ===
        # 全体を覆う床 (0,0) - (5,5)
        slab_t = 0.15
        
        # 少しだけ外側にはみ出させるか、芯々にするか。
        # ここでは柱の外面 (0.25mオフセット) までカバーするとする
        margin = 0.25
        poly = box(0 - margin, 0 - margin, 5 + margin, 5 + margin)
        
        slab = SpatialSlab(
            project_id=project_id,
            geometry=create_geom(poly),
            thickness_mm=slab_t * 1000,
            slab_type_name="S1",
            layer="L2_CONFIRMED",
            status="confirmed"
        )
        session.add(slab)
        print(f"✅ Added 1 Slab")
        
        await session.commit()
        print("\n✨ Test data seeding completed successfully!")
        print(f"Project ID: {project_id}")

if __name__ == "__main__":
    asyncio.run(create_correct_test_data())
