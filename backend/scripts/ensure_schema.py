import asyncio
import os
import sys
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy import text
# Add backend to path robustly (Must be BEFORE import src)
current_dir = os.path.dirname(os.path.abspath(__file__)) # .../backend/scripts
backend_dir = os.path.dirname(current_dir) # .../backend
sys.path.append(backend_dir)
# sys.path.append(os.getcwd())

from src.db.models import Base

async def main():
    db_url = os.environ.get("DATABASE_URL")
    if not db_url:
        print("DATABASE_URL not set")
        return
        
    if "postgresql://" in db_url and "asyncpg" not in db_url:
        db_url = db_url.replace("postgresql://", "postgresql+asyncpg://")
        
    print(f"Recreating schema on: {db_url}")
    engine = create_async_engine(db_url)
    
    async with engine.begin() as conn:
        print("Dropping all tables...")
        await conn.run_sync(Base.metadata.drop_all)
        print("Creating all tables...")
        await conn.run_sync(Base.metadata.create_all)
        print("Schema recreated successfully.")

    await engine.dispose()

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
