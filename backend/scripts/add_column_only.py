"""
Membersカラム追加専用スクリプト
"""
import asyncio
import os
import sys
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

sys.path.append(os.getcwd())
DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@localhost:5432/formwork"
).replace("postgresql://", "postgresql+asyncpg://")

async def add_columns():
    print("🔧 Adding columns to members table...")
    engine = create_async_engine(DATABASE_URL, isolation_level="AUTOCOMMIT")
    
    async with engine.connect() as conn:
        cols = [
            ("grid_id", "UUID REFERENCES grids(id)"),
            ("is_snapped", "BOOLEAN DEFAULT FALSE"),
            ("confidence_score", "FLOAT DEFAULT 1.0")
        ]
        
        for col_name, col_def in cols:
            print(f"  - Processing '{col_name}'...")
            try:
                await conn.execute(text(f"ALTER TABLE members ADD COLUMN IF NOT EXISTS {col_name} {col_def};"))
                print(f"    ✅ Added/Checked '{col_name}'")
            except Exception as e:
                print(f"    ❌ Error adding '{col_name}': {e}")

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(add_columns())
