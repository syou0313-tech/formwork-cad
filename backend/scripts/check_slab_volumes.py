
import asyncio
import logging
import sys
import os

# Ensure backend root is in path
sys.path.append(os.getcwd())

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from src.config import settings

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

async def check():
    db_url = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(db_url, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with async_session() as db:
        # Get latest project
        res = await db.execute(text("SELECT id, name FROM projects ORDER BY created_at DESC LIMIT 1"))
        project = res.fetchone()
        if not project:
            print("No project found.")
            return

        pid = project.id
        print(f"Checking Project: {project.name} ({pid})")

        # Check Member Counts and Geometry Status
        sql = text("""
            SELECT 
                m.type, 
                COUNT(*) as count,
                COUNT(m.solid_geometry) as has_solid,
                COUNT(m.net_geometry) as has_net
            FROM members m
            JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = :pid
            GROUP BY m.type
        """)
        
        res = await db.execute(sql, {"pid": pid})
        rows = res.fetchall()

        print(f"{'Type':<5} | {'Count':<5} | {'Has Solid':<10} | {'Has Net':<10}")
        print("-" * 40)
        
        for r in rows:
            print(f"{r.type:<5} | {r.count:<5} | {r.has_solid:<10} | {r.has_net:<10}")

        if len(rows) == 0:
            print("No members found in this project.")
        
        # Original heavy check (only if we have net geometry)
        # ...

if __name__ == "__main__":
    asyncio.run(check())
