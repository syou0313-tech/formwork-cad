import asyncio
import sys
import os
sys.path.append(os.getcwd())

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from src.config import settings

async def check():
    db_url = settings.DATABASE_URL.replace('postgresql://', 'postgresql+asyncpg://')
    engine = create_async_engine(db_url, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    
    async with async_session() as db:
        # Get latest project
        res = await db.execute(text("SELECT id, name FROM projects ORDER BY created_at DESC LIMIT 1"))
        proj = res.fetchone()
        print(f"Latest Project: {proj.name} ({proj.id})")
        
        # Check Riser position
        sql = text("""
            SELECT m.name, m.pos_y, m.depth
            FROM members m
            JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = :pid
              AND m.name LIKE 'Riser%'
            LIMIT 5
        """)
        res = await db.execute(sql, {"pid": proj.id})
        rows = res.fetchall()
        
        print("Riser Members:")
        for r in rows:
            print(f"  {r.name}: Y = {r.pos_y}, Depth = {r.depth}")
        
        # Expected: y_gen_end = COL_D/2 + 1.5 = 0.4 + 1.5 = 1.9
        # Riser Y should be y_gen_end - depth/2 = 1.9 - 0.05 = 1.85
        print(f"\nExpected Riser Y: ~1.85 (1.9 - 0.05)")

if __name__ == "__main__":
    asyncio.run(check())
