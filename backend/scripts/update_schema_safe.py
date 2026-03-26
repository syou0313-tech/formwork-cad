"""
安全なスキーマ更新スクリプト (Phase 2)
Raw SQLを使用して、ロック競合を回避しながらテーブル作成・カラム追加を行う。
"""
import asyncio
import os
import sys
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

# パス解決
sys.path.append(os.getcwd())
DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@localhost:5432/formwork"
).replace("postgresql://", "postgresql+asyncpg://")

async def update_schema():
    print("🔄 Updating Database Schema Safely...")
    engine = create_async_engine(DATABASE_URL, isolation_level="AUTOCOMMIT")
    
    async with engine.connect() as conn:
        # 1. Create Grids Table
        print("  - Checking/Creating 'grids' table...")
        await conn.execute(text("""
            CREATE TABLE IF NOT EXISTS grids (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                floor_id UUID NOT NULL REFERENCES floors(id) ON DELETE CASCADE,
                axis_type VARCHAR(10) NOT NULL,
                label VARCHAR(50) NOT NULL,
                coordinate FLOAT NOT NULL,
                geometry GEOMETRY(LINESTRING, 0)
            );
        """))
        
        # 2. Add Columns to Members Table
        print("  - Adding columns to 'members' table...")
        # grid_id
        try:
            await conn.execute(text("ALTER TABLE members ADD COLUMN grid_id UUID REFERENCES grids(id);"))
            print("    + Added 'grid_id'")
        except Exception as e:
            if "already exists" in str(e): print("    = 'grid_id' already exists")
            else: print(f"    ! Error adding 'grid_id': {e}")
            
        # is_snapped
        try:
            await conn.execute(text("ALTER TABLE members ADD COLUMN is_snapped BOOLEAN DEFAULT FALSE;"))
            print("    + Added 'is_snapped'")
        except Exception as e:
            if "already exists" in str(e): print("    = 'is_snapped' already exists")
            else: print(f"    ! Error adding 'is_snapped': {e}")

        # confidence_score
        try:
            await conn.execute(text("ALTER TABLE members ADD COLUMN confidence_score FLOAT DEFAULT 1.0;"))
            print("    + Added 'confidence_score'")
        except Exception as e:
            if "already exists" in str(e): print("    = 'confidence_score' already exists")
            else: print(f"    ! Error adding 'confidence_score': {e}")

    print("✅ Schema Update Completed.")

if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(update_schema())
