
import asyncio
import os
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

DB_URL = os.getenv("DATABASE_URL", "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/formwork")

async def verify():
    engine = create_async_engine(DB_URL)
    async with engine.connect() as conn:
        # Define a cube surface
        cube_wkt = "POLYHEDRALSURFACE Z (((0 0 0, 0 1 0, 1 1 0, 1 0 0, 0 0 0)), ((0 0 1, 1 0 1, 1 1 1, 0 1 1, 0 0 1)), ((0 0 0, 1 0 0, 1 0 1, 0 0 1, 0 0 0)), ((1 0 0, 1 1 0, 1 1 1, 1 0 1, 1 0 0)), ((1 1 0, 0 1 0, 0 1 1, 1 1 1, 1 1 0)), ((0 1 0, 0 0 0, 0 0 1, 0 1 1, 0 1 0)))"
        
        # Point inside (0.5, 0.5, 0.5)
        point_wkt = "POINT Z (0.5 0.5 0.5)"
        
        # Test 1: Intersects Surface?
        sql1 = text(f"SELECT ST_3DIntersects(ST_GeomFromEWKT('{cube_wkt}'), ST_GeomFromEWKT('{point_wkt}'))")
        res1 = await conn.execute(sql1)
        val1 = res1.scalar()
        print(f"Point inside Surface: {val1}")
        
        # Test 2: Intersects Solid?
        sql2 = text(f"SELECT ST_3DIntersects(ST_MakeSolid(ST_GeomFromEWKT('{cube_wkt}')), ST_GeomFromEWKT('{point_wkt}'))")
        res2 = await conn.execute(sql2)
        val2 = res2.scalar()
        print(f"Point inside Solid: {val2}")

    await engine.dispose()

if __name__ == "__main__":
    if os.name == 'nt':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(verify())
