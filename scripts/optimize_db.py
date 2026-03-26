import asyncio
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy import text

DATABASE_URL = "postgresql+asyncpg://postgres:postgres@localhost:5432/formwork"

async def optimize():
    engine = create_async_engine(DATABASE_URL)
    async with engine.begin() as conn:
        print("Optimizing DB with GIST indexes...")
        
        try:
            # Drop if exists to avoid error? Or IF NOT EXISTS (PG 9.5+)
            await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_members_solid_geom ON members USING GIST (solid_geometry gist_geometry_ops_nd)"))
            print("Created index on solid_geometry.")
        except Exception as e:
            print(f"Index error: {e}")

        try:
            await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_members_net_geom ON members USING GIST (net_geometry gist_geometry_ops_nd)"))
            print("Created index on net_geometry.")
        except Exception as e:
            print(f"Index error: {e}")
            
    print("Optimization Complete.")

if __name__ == "__main__":
    asyncio.run(optimize())
