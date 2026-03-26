"""
DBデータ確認スクリプト
Gridデータの登録数を確認する。
"""
import asyncio
import sys
import os
from sqlalchemy import text, select, func
from sqlalchemy.ext.asyncio import create_async_engine

sys.path.append(os.getcwd())
DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@localhost:5432/formwork"
).replace("postgresql://", "postgresql+asyncpg://")

async def check_content():
    print("🔍 Checking Database Content...")
    engine = create_async_engine(DATABASE_URL)
    
    async with engine.connect() as conn:
        # Count Grids
        res = await conn.execute(text("SELECT count(*) FROM grids;"))
        grid_count = res.scalar()
        print(f"  - Grids Count: {grid_count}")
        
        # Count Members with Grid ID
        res = await conn.execute(text("SELECT count(*) FROM members WHERE grid_id IS NOT NULL;"))
        linked_count = res.scalar()
        print(f"  - Linked Members Count: {linked_count}")
        
        # Sample Grids
        if grid_count > 0:
            res = await conn.execute(text("SELECT label, coordinate, axis_type FROM grids LIMIT 5;"))
            print("  - Sample Grids:")
            for row in res.fetchall():
                print(f"    {row}")

if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(check_content())
