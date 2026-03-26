import asyncio
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy import text

DATABASE_URL = "postgresql+asyncpg://postgres:postgres@localhost:5432/formwork"

async def migrate():
    engine = create_async_engine(DATABASE_URL)
    async with engine.begin() as conn:
        print("Starting DB Migration for SFCGAL...")
        
        # 1. Enable Extension (Idempotent)
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS postgis_sfcgal"))
        
        # 2. Add Columns if not exist
        # solid_geometry for raw 3D solid
        try:
            await conn.execute(text("ALTER TABLE members ADD COLUMN IF NOT EXISTS solid_geometry geometry(POLYHEDRALSURFACEZ, 0)"))
            print("Added 'solid_geometry' column.")
        except Exception as e:
            print(f"Skipped solid_geometry: {e}")

        # net_geometry for calculation result
        try:
            await conn.execute(text("ALTER TABLE members ADD COLUMN IF NOT EXISTS net_geometry geometry(POLYHEDRALSURFACEZ, 0)"))
            print("Added 'net_geometry' column.")
        except Exception as e:
            print(f"Skipped net_geometry: {e}")
            
    print("Migration Complete.")

if __name__ == "__main__":
    asyncio.run(migrate())
