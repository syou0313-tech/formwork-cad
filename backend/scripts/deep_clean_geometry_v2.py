
import asyncio
import sys
import os
import logging
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

sys.path.append(os.getcwd())
try:
    from src.config import settings
except ImportError:
    sys.path.append(os.path.join(os.getcwd(), "backend"))
    from src.config import settings

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("DeepCleanGeometryV2")

async def deep_clean_v2():
    db_url = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(db_url, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with async_session() as db:
        res = await db.execute(text("SELECT id FROM projects ORDER BY created_at DESC LIMIT 1"))
        pid = res.scalar()
        print(f"Project ID: {pid}")
        
        print("Starting Deep Geometry Cleaning V2 (ST_Dump method)...")

        # 1. PolyhedralSurface を ST_Dump で分解して MultiPolygon Z に再構築
        # これが最も確実な変換方法
        
        print("Converting PolyhedralSurface to MultiPolygon Z...")
        convert_sql = text("""
            UPDATE members m
            SET solid_geometry = sub.new_geom,
                net_geometry = sub.new_geom
            FROM (
                SELECT 
                    id,
                    ST_Multi(ST_Collect(d.geom)) as new_geom
                FROM members,
                     LATERAL ST_Dump(solid_geometry) d
                WHERE solid_geometry IS NOT NULL
                  AND ST_GeometryType(geometry(solid_geometry)) IN ('ST_PolyhedralSurface', 'ST_Tin')
                GROUP BY id
            ) AS sub
            WHERE m.id = sub.id;
        """)
        
        try:
            res = await db.execute(convert_sql)
            await db.commit()
            print(f"  Conversion executed. {res.rowcount} rows affected.")
        except Exception as e:
            print(f"  Conversion Failed: {e}")
            await db.rollback()

        # 2. 確認
        check_sql = text("""
            SELECT ST_GeometryType(geometry(solid_geometry)) as gtype, COUNT(*) 
            FROM members 
            WHERE solid_geometry IS NOT NULL
            GROUP BY gtype
        """)
        res = await db.execute(check_sql)
        print("  Post-Conversion Types:")
        for row in res.fetchall():
            print(f"    {row.gtype} - {row.count} records")

        print("Deep Clean V2 Complete.")

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(deep_clean_v2())
