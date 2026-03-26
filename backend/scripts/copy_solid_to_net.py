import asyncio
import sys
import os
sys.path.append(os.getcwd())

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from src.config import settings

async def run():
    db_url = settings.DATABASE_URL.replace('postgresql://', 'postgresql+asyncpg://')
    engine = create_async_engine(db_url, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    
    async with async_session() as db:
        res = await db.execute(text("SELECT id FROM projects ORDER BY created_at DESC LIMIT 1"))
        pid = res.scalar()
        print(f"Setting net = solid for project {pid}")
        await db.execute(text("UPDATE members m SET net_geometry = solid_geometry FROM floors f WHERE m.floor_id = f.id AND f.project_id = :pid"), {"pid": pid})
        await db.commit()
        print("Done - net_geometry set to solid_geometry")

if __name__ == "__main__":
    asyncio.run(run())
