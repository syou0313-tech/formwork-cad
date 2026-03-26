
import asyncio
import logging
import sys
import os

sys.path.append(os.getcwd())

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from src.config import settings

async def check():
    db_url = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(db_url, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with async_session() as db:
        res = await db.execute(text("SELECT id FROM projects ORDER BY created_at DESC LIMIT 1"))
        pid = res.scalar()
        
        sql = text("""
            SELECT 
                m.name, 
                ST_Volume(m.solid_geometry) as v_solid, 
                ST_Volume(m.net_geometry) as v_net,
                (ST_Volume(m.solid_geometry) - ST_Volume(m.net_geometry)) as diff
            FROM members m
            JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = :pid
              AND m.type = 'SLB'
            ORDER BY m.name
        """)
        
        rows = (await db.execute(sql, {"pid": pid})).fetchall()
        
        print(f"{'Name':<15} | {'Solid':<8} | {'Net':<8} | {'Diff':<8}")
        print("-" * 50)
        cut_count = 0
        for r in rows:
            is_cut = r.diff > 0.0001
            if is_cut: cut_count += 1
            print(f"{r.name:<15} | {r.v_solid:<8.3f} | {r.v_net:<8.3f} | {r.diff:<8.3f} {'CUT' if is_cut else ''}")
            
        print(f"\nTotal Slabs: {len(rows)}")
        print(f"Cut Slabs: {cut_count}")

if __name__ == "__main__":
    asyncio.run(check())
