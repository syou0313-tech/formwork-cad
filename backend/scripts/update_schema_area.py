"""
Add formwork_area column to members table
"""
import asyncio
import sys
import os

current_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.abspath(os.path.join(current_dir, '..'))
sys.path.insert(0, project_root)

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from src.config import settings

async def update_schema():
    db_url = settings.DATABASE_URL.replace('postgresql://', 'postgresql+asyncpg://')
    engine = create_async_engine(db_url, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    print("=" * 60)
    print("Adding formwork_area column")
    print("=" * 60)

    async with async_session() as db:
        try:
            sql = text("ALTER TABLE members ADD COLUMN IF NOT EXISTS formwork_area FLOAT;")
            await db.execute(sql)
            await db.commit()
            print("[SUCCESS] formwork_area column added (or already exists).")
            
            # Verify
            sql_check = text("SELECT count(*) FROM members WHERE formwork_area IS NOT NULL")
            res = await db.execute(sql_check)
            count = res.scalar()
            print(f"Current rows with formwork_area set: {count}")
            
        except Exception as e:
            print(f"[ERROR] {e}")

if __name__ == "__main__":
    asyncio.run(update_schema())
