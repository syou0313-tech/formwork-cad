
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
    # Fallback for script run
    sys.path.append(os.path.join(os.getcwd(), "backend"))
    from src.config import settings

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("DeepCleanGeometry")

async def deep_clean():
    db_url = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(db_url, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with async_session() as db:
        res = await db.execute(text("SELECT id FROM projects ORDER BY created_at DESC LIMIT 1"))
        pid = res.scalar()
        print(f"Project ID: {pid}")
        
        print("Starting Deep Geometry Cleaning...")
        
        # 1. まず全てのNULLでないジオメトリのタイプを確認
        check_sql = text("""
            SELECT ST_GeometryType(geometry(solid_geometry)) as gtype, COUNT(*) 
            FROM members 
            WHERE solid_geometry IS NOT NULL
            GROUP BY gtype
        """)
        res = await db.execute(check_sql)
        for row in res.fetchall():
            print(f"  Existing Type: {row.gtype} - {row.count} records")

        # 2. 強制的にMultiPolygon Z に変換する update
        # ST_Tesselate -> ST_CollectionExtract(..., 3) という経路も有効かもしれないが
        # ここではキャストを明示的に行う
        # ちなみにSFCGALの関数 ST_Tesselate は PolyhedralSurface を TIN に変える
        
        print("Converting to MultiPolygon Z (Force)...")
        convert_sql = text("""
            UPDATE members m
            SET solid_geometry = ST_Multi(ST_CollectionExtract(ST_MakeValid(geometry(solid_geometry)), 3))
            WHERE solid_geometry IS NOT NULL;
        """)
        
        try:
            await db.execute(convert_sql)
            await db.commit()
            print("  Conversion executed successfully.")
        except Exception as e:
            print(f"  Conversion Failed: {e}")
            await db.rollback()

        # 3. 再確認
        res = await db.execute(check_sql)
        print("  Post-Conversion Types:")
        for row in res.fetchall():
            print(f"    {row.gtype} - {row.count} records")

        # 4. net_geometryのリセット
        print("Resetting net_geometry to cleaned solid_geometry...")
        await db.execute(text("UPDATE members SET net_geometry = solid_geometry WHERE solid_geometry IS NOT NULL"))
        await db.commit()
        
        print("Deep Clean Complete.")

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(deep_clean())
