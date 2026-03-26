
import asyncio
import sys
import uuid
import time
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker

if sys.platform == 'win32':
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

DATABASE_URL = "postgresql+asyncpg://postgres:postgres@db:5432/formwork"

async def test():
    print("Testing SUCCESSFUL SQLAlchemy Async INSERT...")
    engine = create_async_engine(DATABASE_URL, echo=True)
    async_session_maker = async_sessionmaker(engine, class_=AsyncSession)
    
    async with async_session_maker() as session:
        try:
            print("Step 1: INSERT with Unique Name")
            org_id = str(uuid.uuid4())
            ts = int(time.time())
            unique_name = f"Test Org {ts} {org_id[:8]}"
            await session.execute(text("INSERT INTO organizations (id, name) VALUES (:id, :name)"), {"id": org_id, "name": unique_name})
            
            print("Step 2: COMMIT")
            await session.commit()
            print("SUCCESS")
            
            print("Step 3: Verify SELECT")
            res = await session.execute(text("SELECT name FROM organizations WHERE id = :id"), {"id": org_id})
            print(f"Verified Name: {res.scalar()}")
            
        except Exception as e:
            print(f"Error: {e}")
            import traceback
            traceback.print_exc()
        finally:
            await engine.dispose()

if __name__ == "__main__":
    asyncio.run(test())
