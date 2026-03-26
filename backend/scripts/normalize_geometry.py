
import asyncio
import sys
import os
import logging
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

sys.path.append(os.getcwd())
from src.config import settings

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("NormalizeGeometry")

async def normalize():
    db_url = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(db_url, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with async_session() as db:
        res = await db.execute(text("SELECT id FROM projects ORDER BY created_at DESC LIMIT 1"))
        pid = res.scalar()
        print(f"Project ID: {pid}")
        
        print("Converting all solids to standard MultiPolygons (Removing PolyhedralSurface)...")
        
        # 3Dソリッドを一度ダンプして、ポリゴンとして収集し直し、MultiPolygon Z として再構築する
        # これにより、PostGISの演算機能との互換性が最大化される
        sql = text("""
            UPDATE members m
            SET solid_geometry = sub.new_geom,
                net_geometry = sub.new_geom
            FROM (
                SELECT 
                    id,
                    ST_CollectionExtract(
                        ST_MakeValid(
                            ST_Multi(
                                CAST(solid_geometry AS geometry)
                            )
                        ), 
                        3 -- Extract Polygons/MultiPolygons
                    ) as new_geom
                FROM members
                WHERE solid_geometry IS NOT NULL
                  AND ST_GeometryType(CAST(solid_geometry AS geometry)) IN ('ST_PolyhedralSurface', 'ST_Tin')
            ) AS sub
            WHERE m.id = sub.id;
        """)
        
        try:
            # まずPolyhedralSurfaceがあるか確認
            check = await db.execute(text("""
                SELECT COUNT(*) FROM members 
                WHERE solid_geometry IS NOT NULL 
                AND ST_GeometryType(CAST(solid_geometry AS geometry)) = 'ST_PolyhedralSurface'
            """))
            count = check.scalar()
            print(f"Detected PolyhedralSurfaces: {count}")
            
            if count > 0:
                await db.execute(sql)
                await db.commit()
                print("Normalization Complete: Converted to MultiPolygonZ.")
            else:
                print("No normalization needed.")
                
        except Exception as e:
            print(f"Normalization Failed: {e}")
            await db.rollback()

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(normalize())
