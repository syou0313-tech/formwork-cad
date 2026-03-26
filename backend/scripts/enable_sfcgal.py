import asyncio
import os
import sys
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy import text

# Add backend to path
sys.path.append(os.path.join(os.getcwd(), "backend"))

async def main():
    db_url = os.environ.get("DATABASE_URL")
    if not db_url:
        print("DATABASE_URL not set")
        return
        
    if "postgresql://" in db_url and "asyncpg" not in db_url:
        db_url = db_url.replace("postgresql://", "postgresql+asyncpg://")
        
    engine = create_async_engine(db_url)
    async with engine.connect() as conn:
        try:
            print("Attempting to enable postgis_sfcgal...")
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS postgis_sfcgal;"))
            await conn.commit()
            print("Successfully enabled postgis_sfcgal (or already enabled).")
            
            # Verify
            res = await conn.execute(text("SELECT postgis_full_version()"))
            print(f"PostGIS Version: {res.scalar()}")
        except Exception as e:
            print(f"Error enabling postgis_sfcgal: {e}")

    await engine.dispose()

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
