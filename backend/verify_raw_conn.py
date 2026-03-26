
import asyncio
import sys
import uuid
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

if sys.platform == 'win32':
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

DATABASE_URL = "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/formwork"

async def test_conn():
    print("Testing Raw Async Connection...")
    engine = create_async_engine(DATABASE_URL)
    
    async with engine.begin() as conn:
        try:
            print("Running INSERT...")
            org_id = str(uuid.uuid4())
            await conn.execute(text("INSERT INTO organizations (id, name) VALUES (:id, :name)"), {"id": org_id, "name": "Raw Async Org"})
            print("INSERT OK (Auto-committed by begin())")
        except Exception as e:
            print(f"Error: {e}")
            import traceback
            traceback.print_exc()
    
    await engine.dispose()
    print("DONE")

if __name__ == "__main__":
    asyncio.run(test_conn())
