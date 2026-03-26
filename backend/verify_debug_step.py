
import sys
import os
import asyncio
import uuid
import logging
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker

if sys.platform == 'win32':
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

DATABASE_URL = "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/formwork"

async def verify_loop():
    print("🚀 [Debug] Step-by-step verification...")
    
    engine = create_async_engine(DATABASE_URL, echo=True)
    async_session_maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with async_session_maker() as db:
        try:
            print("Step 1: INSERT Org")
            org_id = str(uuid.uuid4())
            await db.execute(text("INSERT INTO organizations (id, name) VALUES (:id, :name)"), {"id": org_id, "name": "Debug Org"})
            
            print("Step 2: COMMIT Org")
            await db.commit()
            
            print("Step 3: SELECT Org")
            res = await db.execute(text("SELECT name FROM organizations WHERE id = :id"), {"id": org_id})
            name = res.scalar()
            print(f"Result: {name}")
            
            print("SUCCESS")
        except Exception as e:
            print(f"FAIL: {e}")
            import traceback
            traceback.print_exc()
        finally:
            await engine.dispose()

if __name__ == "__main__":
    asyncio.run(verify_loop())
