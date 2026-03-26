
import asyncio
import os
import sys
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

# Adjust path to find modules if necessary
sys.path.append(os.path.join(os.path.dirname(__file__), '..'))

# DB Config
DB_URL = os.getenv("DATABASE_URL", "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/formwork")

async def verify_surface_subtraction():
    engine = create_async_engine(DB_URL)
    async with engine.connect() as conn:
        print("--- Verifying Surface Subtraction Logic ---")
        
        # Test Case: Box A (0,0,0 to 10,10,10) and Box B (10,0,0 to 20,10,10)
        # They touch at X=10 face.
        # Surface Area of A: 10*10*6 = 600.
        # Touching Face: 10*10 = 100.
        # Expected Exposed Area: 500.

        sql = text("""
            WITH 
            box_a AS (
                SELECT ST_Extrude(ST_GeomFromText('POLYGON((0 0, 10 0, 10 10, 0 10, 0 0))'), 0, 0, 10) as geom
            ),
            box_b AS (
                SELECT ST_MakeSolid(ST_Extrude(ST_GeomFromText('POLYGON((10 0, 20 0, 20 10, 10 10, 10 0))'), 0, 0, 10)) as geom
            ),
            diff_result AS (
                SELECT ST_3DDifference(a.geom, b.geom) as exposed_surf
                FROM box_a a, box_b b
            )
            SELECT 
                ST_AsText(ST_3DIntersection(a.geom, b.geom)) as interact_wkt,
                ST_Dimension(ST_3DIntersection(a.geom, b.geom)) as interact_dim,
                ST_IsEmpty(ST_3DIntersection(a.geom, b.geom)) as interact_empty
            FROM box_a a, diff_result, box_b b;
        """)

        try:
            result = await conn.execute(sql)
            row = result.fetchone()
            if row:
                print(f"Interact WKT: {row.interact_wkt}")
                print(f"Interact Dim: {row.interact_dim}")
                print(f"Interact Empty: {row.interact_empty}")


            else:
                print("FAILURE: No result returned.")

        except Exception as e:
            print(f"ERROR: {e}")

    await engine.dispose()

if __name__ == "__main__":
    asyncio.run(verify_surface_subtraction())
