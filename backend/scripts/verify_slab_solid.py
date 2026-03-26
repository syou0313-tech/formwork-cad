
import asyncio
import os
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

DB_URL = os.getenv("DATABASE_URL", "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/formwork")

async def verify():
    engine = create_async_engine(DB_URL)
    async with engine.connect() as conn:
        # Test: Is the slab WKT a valid solid?
        slab_wkt = "POLYHEDRALSURFACE Z (((0 0 0, 2 0 0, 2 2 0, 0 2 0, 0 0 0)), ((0 0 0.5, 0 2 0.5, 2 2 0.5, 2 0 0.5, 0 0 0.5)), ((0 0 0, 0 0 0.5, 2 0 0.5, 2 0 0, 0 0 0)), ((2 0 0, 2 0 0.5, 2 2 0.5, 2 2 0, 2 0 0)), ((2 2 0, 2 2 0.5, 0 2 0.5, 0 2 0, 2 2 0)), ((0 2 0, 0 2 0.5, 0 0 0.5, 0 0 0, 0 2 0)))"

        # Test point INSIDE slab at Z=0.498
        test_point_wkt = "POINT Z (1 1 0.498)"

        sql = text(f"""
            SELECT
                ST_IsSolid(ST_MakeSolid(ST_GeomFromEWKT('{slab_wkt}'))) as is_solid,
                ST_3DIntersects(ST_MakeSolid(ST_GeomFromEWKT('{slab_wkt}')), ST_GeomFromEWKT('{test_point_wkt}')) as intersects
        """)
        result = await conn.execute(sql)
        row = result.fetchone()

        print(f"Is Solid: {row.is_solid}")
        print(f"Intersects Point at Z=0.498: {row.intersects}")

    await engine.dispose()

if __name__ == "__main__":
    if os.name == 'nt':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(verify())
