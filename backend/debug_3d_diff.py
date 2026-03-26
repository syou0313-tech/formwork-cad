
import asyncio
import os
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

# DB settings
DB_USER = os.getenv("POSTGRES_USER", "postgres")
DB_PASSWORD = os.getenv("POSTGRES_PASSWORD", "postgres")
DB_HOST = os.getenv("POSTGRES_HOST", "localhost")
DB_PORT = os.getenv("POSTGRES_PORT", "5434")
DB_NAME = os.getenv("POSTGRES_DB", "formwork_test")
DATABASE_URL = f"postgresql+asyncpg://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{DB_NAME}"

async def run_debug():
    engine = create_async_engine(DATABASE_URL, echo=False)
    async_session = sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    async with async_session() as session:
        print("Connected to DB")
        
        # 1. Define Geometries (as in test)
        # Wall (2D Footprint)
        wall_poly = "POLYGON((0.0 2.0, 3.0 2.0, 3.0 2.2, 0.0 2.2, 0.0 2.0))"
        # Beam (2D Footprint)
        bem_poly = "POLYGON((1.3 1.0, 1.7 1.0, 1.7 4.0, 1.3 4.0, 1.3 1.0))"
        
        # 2. Extrude to Valid Solids (PolyhedralSurface)
        # Wall: H=3.0, Z=0.0
        # Beam: H=0.6, Z=2.4
        
        setup_q = text("""
            WITH raw_geom AS (
                SELECT 
                    ST_GeomFromText(:w_geom) as w_geom,
                    ST_GeomFromText(:b_geom) as b_geom
            ),
            solids AS (
                SELECT
                    ST_Translate(ST_Extrude(ST_Force3D(w_geom), 0::float, 0::float, 3.0::float), 0::float, 0::float, 0.0::float) as w_solid,
                    ST_Translate(ST_Extrude(ST_Force3D(b_geom), 0::float, 0::float, 0.6::float), 0::float, 0::float, 2.4::float) as b_solid
                FROM raw_geom
            )
            SELECT ST_AsText(w_solid), ST_AsText(b_solid) FROM solids
        """)
        
        rows = (await session.execute(setup_q, {"w_geom": wall_poly, "b_geom": bem_poly})).fetchone()
        w_solid_wkt = rows[0]
        b_solid_wkt = rows[1]
        
        print(f"Wall Solid Generated (First 100): {w_solid_wkt[:100]}...")
        print(f"Beam Solid Generated (First 100): {b_solid_wkt[:100]}...")
        
        # 3. Test ST_3DDifference Variations
        
        # Variation A: Original BATCH_DIFF Logic
        # ST_Force3D(ST_3DDifference(ST_MakeSolid(w), ST_MakeSolid(b)))
        print("\n--- Variation A: Standard ST_3DDifference ---")
        var_a = text("""
            SELECT 
                ST_GeometryType(res), 
                ST_Volume(ST_MakeSolid(res)), 
                ST_AsText(res)
            FROM (
                SELECT ST_Force3D(
                    ST_3DDifference(
                        ST_MakeSolid(ST_GeomFromText(:w)),
                        ST_MakeSolid(ST_GeomFromText(:b))
                    )
                ) as res
            ) sub
        """)
        try:
            r = (await session.execute(var_a, {"w": w_solid_wkt, "b": b_solid_wkt})).fetchone()
            print(f"Type: {r[0]}, Vol: {r[1]}")
            print(f"WKT: {r[2][:200]}...")
        except Exception as e:
            print(f"Error: {e}")

        # Variation B: With Union (Even if single)
        print("\n--- Variation B: With ST_Union on Subtrahend ---")
        var_b = text("""
            SELECT 
                ST_GeometryType(res), 
                ST_Volume(ST_MakeSolid(res)),
                ST_AsText(res)
            FROM (
                SELECT ST_Force3D(
                    ST_3DDifference(
                        ST_MakeSolid(ST_GeomFromText(:w)),
                        ST_MakeSolid(ST_Union(ST_GeomFromText(:b)))
                    )
                ) as res
            ) sub
        """)
        try:
            r = (await session.execute(var_b, {"w": w_solid_wkt, "b": b_solid_wkt})).fetchone()
            print(f"Type: {r[0]}, Vol: {r[1]}")
            print(f"WKT: {r[2][:200]}...")
        except Exception as e:
            print(f"Error: {e}")
            
        # Variation C: With ST_CollectionExtract(..., 3)
        print("\n--- Variation C: With ST_CollectionExtract(..., 3) ---")
        var_c = text("""
            SELECT 
                ST_GeometryType(res), 
                ST_Volume(ST_MakeSolid(res)),
                ST_AsText(res)
            FROM (
                SELECT ST_CollectionExtract(ST_Force3D(
                    ST_3DDifference(
                        ST_MakeSolid(ST_GeomFromText(:w)),
                        ST_MakeSolid(ST_GeomFromText(:b))
                    )
                ), 3) as res
            ) sub
        """)
        try:
            r = (await session.execute(var_c, {"w": w_solid_wkt, "b": b_solid_wkt})).fetchone()
            print(f"Type: {r[0]}, Vol: {r[1]}")
            print(f"WKT: {r[2][:200]}...")
        except Exception as e:
            print(f"Error: {e}")

    await engine.dispose()

if __name__ == "__main__":
    asyncio.run(run_debug())
