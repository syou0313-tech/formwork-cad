
import asyncio
import sys
import uuid
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker

if sys.platform == 'win32':
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

DATABASE_URL = "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/formwork"

async def test_conn():
    print("Testing DB INSERT after successful SELECT...")
    engine = create_async_engine(DATABASE_URL)
    async_session_maker = async_sessionmaker(engine, class_=AsyncSession)
    
    async with async_session_maker() as session:
        try:
            # Step 1: SELECT (Already proven to work)
            res = await session.execute(text("SELECT count(*) FROM organizations"))
            print(f"Initial count: {res.scalar()}")
            
            # Step 2: INSERT
            print("Running INSERT...")
            org_id = str(uuid.uuid4())
            await session.execute(text("INSERT INTO organizations (id, name) VALUES (:id, :name)"), {"id": org_id, "name": "Test Org"})
            
            # Step 3: COMMIT
            print("Committing...")
            await session.commit()
            print("SUCCESS")
            
        except Exception as e:
            print(f"Error: {e}")
            import traceback
            traceback.print_exc()
        finally:
            await engine.dispose()

if __name__ == "__main__":
    asyncio.run(test_conn())
