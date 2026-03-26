"""
Verify ST_3DArea for vertical surfaces
"""
import asyncio
import sys
import os

current_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.abspath(os.path.join(current_dir, '..'))
sys.path.insert(0, project_root)

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from src.config import settings


async def test_3d_area():
    db_url = settings.DATABASE_URL.replace('postgresql://', 'postgresql+asyncpg://')
    engine = create_async_engine(db_url, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    print("=" * 70)
    print("ST_3DArea 検証")
    print("=" * 70)

    async with async_session() as db:
        # 垂直な面 (0.8m x 3.0m = 2.4m2)
        sql = text("""
            WITH 
            vertical_face AS (
                SELECT ST_GeomFromText('POLYGON((0 0 0, 0 0.8 0, 0 0.8 3, 0 0 3, 0 0 0))') as geom
            ),
            beam AS (
                 -- 梁: 0.4m x 2m, 高さ0.6m, 底面Z=2.4
                 -- 柱の側面(幅0.8, 高さ3.0)の上部 0.6m 部分と交差するはず
                 -- 交差エリア幅: 0.8m (柱幅全域) か 0.4m (梁幅)? 
                 -- 梁の座標: POLYGON((-0.5 0.2, 1.5 0.2, 1.5 0.6, -0.5 0.6, -0.5 0.2)) -> Y: 0.2~0.6
                 -- 柱: Y: 0.0~0.8. 
                 -- つまり Y: 0.2~0.6 の範囲で重なる。幅 0.4m。
                 -- 高さ: Z=2.4 ~ 3.0. 高さ 0.6m。
                 -- 期待される交差面積: 幅0.4m * 高さ0.6m = 0.24 m2 ?
                SELECT ST_Translate(
                    ST_MakeSolid(ST_Extrude(
                        ST_GeomFromText('POLYGON((-0.5 0.2, 1.5 0.2, 1.5 0.6, -0.5 0.6, -0.5 0.2))'),
                        0, 0, 0.6
                    )),
                    0, 0, 2.4
                ) as geom
            )
            SELECT 
                ST_Area(vf.geom) as area_2d,
                ST_3DArea(vf.geom) as area_3d,
                ST_3DArea(ST_3DDifference(vf.geom, b.geom)) as net_area_3d
            FROM vertical_face vf, beam b
        """)
        
        try:
            res = await db.execute(sql)
            r = res.fetchone()
            print(f"  2D Area: {r.area_2d}")
            print(f"  3D Area: {r.area_3d} (期待値: 2.4)")
            print(f"  Net 3D Area: {r.net_area_3d}")
            
            diff = r.area_3d - r.net_area_3d
            print(f"  減算された面積: {diff} (期待値: 0.24?)")
            
        except Exception as e:
            print(f"  [ERROR] {e}")

if __name__ == "__main__":
    asyncio.run(test_3d_area())
