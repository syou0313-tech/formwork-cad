import asyncio
import sys
import os

# Ensure /app is in sys.path
sys.path.append('/app')

from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

from src.db.models import Project
from src.config import settings

async def check_data():
    print("Connecting to DB...")
    db_url = settings.DATABASE_URL
    if db_url.startswith("postgresql://"):
        db_url = db_url.replace("postgresql://", "postgresql+asyncpg://")

    engine = create_async_engine(db_url, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with async_session() as db:
        print("Checking Projects...")
        stmt = select(Project)
        result = await db.execute(stmt)
        all_projects = result.scalars().all()
        
        # Filter in Python to avoid encoding issues
        projects = [p for p in all_projects if "新栄" in p.name]
        
        if projects:
            print(f"✅ Found {len(projects)} projects:")
            for p in projects:
                print(f"  - {p.name} (ID: {p.id})")
        else:
            print("❌ No projects found matching '新栄'")

    await engine.dispose()

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    try:
        asyncio.run(check_data())
    except Exception as e:
        print(f"Error: {e}")
        import traceback
        traceback.print_exc()
