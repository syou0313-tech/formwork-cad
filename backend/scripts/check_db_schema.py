"""
DBスキーマ確認スクリプト
membersテーブルのカラムとgridsテーブルの存在を確認する。
"""
import asyncio
import sys
import os
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

sys.path.append(os.getcwd())
DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@localhost:5432/formwork"
).replace("postgresql://", "postgresql+asyncpg://")

async def check_schema():
    print("🔍 Checking Database Schema...")
    engine = create_async_engine(DATABASE_URL)
    
    async with engine.connect() as conn:
        # Check grids table
        print("  - Checking 'grids' table existence...")
        res = await conn.execute(text("SELECT to_regclass('public.grids');"))
        if res.scalar():
            print("    ✅ 'grids' table exists.")
        else:
            print("    ❌ 'grids' table MISSING.")

        # Check members columns
        print("  - Checking 'members' columns...")
        res = await conn.execute(text("""
            SELECT column_name 
            FROM information_schema.columns 
            WHERE table_name='members';
        """))
        columns = [row[0] for row in res.fetchall()]
        
        required = ['grid_id', 'is_snapped', 'confidence_score']
        for col in required:
            if col in columns:
                print(f"    ✅ Column '{col}' exists.")
            else:
                print(f"    ❌ Column '{col}' MISSING.")

if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(check_schema())
