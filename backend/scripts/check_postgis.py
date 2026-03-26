import asyncio
import os
import sys
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy import text

# Add backend to path to load config if needed (but currently using env var)
sys.path.append(os.path.join(os.getcwd(), "backend"))

async def main():
    db_url = os.environ.get("DATABASE_URL")
    if not db_url:
        print("DATABASE_URL not set")
        return
        
    # asyncpg adapter required
    if "postgresql://" in db_url and "asyncpg" not in db_url:
        db_url = db_url.replace("postgresql://", "postgresql+asyncpg://")
        
    engine = create_async_engine(db_url)
    async with engine.connect() as conn:
        try:
            res = await conn.execute(text("SELECT postgis_full_version()"))
            version = res.scalar()
            print(f"PostGIS Version: {version}")
        except Exception as e:
            print(f"Error checking PostGIS: {e}")
            
        # Check extensions
        try:
            res = await conn.execute(text("SELECT extname FROM pg_extension"))
            exts = [row[0] for row in res.fetchall()]
            print(f"Installed Extensions: {exts}")
        except Exception as e:
            print(f"Error checking extensions: {e}")

    await engine.dispose()

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
