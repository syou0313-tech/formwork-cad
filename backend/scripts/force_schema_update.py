"""
強制スキーマ更新スクリプト (Phase 2 - Aggressive)
全DB接続を切断し、GridsテーブルをDROP/CREATEし、Membersカラムを追加する。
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

async def force_update():
    print("🚀 Force Updating Database Schema (Aggressive)...")
    engine = create_async_engine(DATABASE_URL, isolation_level="AUTOCOMMIT")
    
    async with engine.connect() as conn:
        # 1. Kill ALL other connections
        print("  - Killing ALL other connections...")
        try:
            await conn.execute(text("""
                SELECT pg_terminate_backend(pid)
                FROM pg_stat_activity
                WHERE pid != pg_backend_pid()
                  AND datname = current_database();
            """))
            print("    -> Killed.")
        except Exception as e:
            print(f"    ! Error killing connections: {e}")

        # 2. Update Schema
        print("  - Applying Schema Update...")
        
        # Create Grids (DROP first)
        print("    - Re-creating 'grids' table...")
        await conn.execute(text("DROP TABLE IF EXISTS grids CASCADE;"))
        await conn.execute(text("""
            CREATE TABLE grids (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                floor_id UUID NOT NULL REFERENCES floors(id) ON DELETE CASCADE,
                axis_type VARCHAR(10) NOT NULL,
                label VARCHAR(50) NOT NULL,
                coordinate FLOAT NOT NULL,
                geometry GEOMETRY(LINESTRING, 0)
            );
        """))
        
        # Add Columns to Members
        cols = [
            ("grid_id", "UUID REFERENCES grids(id)"),
            ("is_snapped", "BOOLEAN DEFAULT FALSE"),
            ("confidence_score", "FLOAT DEFAULT 1.0")
        ]
        
        for col_name, col_def in cols:
            try:
                await conn.execute(text(f"ALTER TABLE members ADD COLUMN IF NOT EXISTS {col_name} {col_def};"))
                print(f"    + Added/Checked column '{col_name}'")
            except Exception as e:
                print(f"    ! Error adding '{col_name}': {e}")

    print("✅ Force Schema Update Completed.")

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(force_update())
