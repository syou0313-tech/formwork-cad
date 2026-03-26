
import asyncio
import os
import sys

# Ensure backend path is in sys.path
sys.path.append(os.getcwd())

from app.db.database import engine
from sqlalchemy import inspect
from sqlalchemy import text

async def check_tables():
    print("=== Checking Database Tables ===")
    try:
        async with engine.connect() as conn:
            # Check if tables exist
            result = await conn.execute(text("SELECT table_name FROM information_schema.tables WHERE table_schema='public'"))
            tables = [row[0] for row in result.fetchall()]
            print(f"Found {len(tables)} tables: {tables}")
            
            required_tables = ["projects", "drawings", "annotations", "spatial_slabs"]
            missing = [t for t in required_tables if t not in tables]
            
            if missing:
                print(f"[ERROR] MISSING TABLES: {missing}")
            else:
                print("[OK] All core tables present.")
                
            # Check projects columns
            if "projects" in tables:
                cols = await conn.execute(text("SELECT column_name FROM information_schema.columns WHERE table_name='projects'"))
                columns = [row[0] for row in cols.fetchall()]
                print(f"Projects columns: {columns}")

    except Exception as e:
        print(f"[ERROR] Database Error: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(check_tables())
