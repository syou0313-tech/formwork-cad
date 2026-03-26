
import asyncio
import sys
import uuid
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker

if sys.platform == 'win32':
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

DATABASE_URL = "postgresql+asyncpg://postgres:postgres@db:5432/formwork"

async def test():
    print("Testing Minimal SQLAlchemy Async INSERT...")
    engine = create_async_engine(DATABASE_URL)
    async_session_maker = async_sessionmaker(engine, class_=AsyncSession)
    
    async with async_session_maker() as session:
        try:
            print("Step 1: SELECT 1")
            res = await session.execute(text("SELECT 1"))
            print(f"Result: {res.scalar()}")
            
            print("Step 2: INSERT Org")
            org_id = str(uuid.uuid4())
            await session.execute(text("INSERT INTO organizations (id, name) VALUES (:id, :name)"), {"id": org_id, "name": "Minimal Test Org"})
            
            print("Step 3: COMMIT")
            await session.commit()
            print("SUCCESS")
        except Exception as e:
            print(f"Error: {e}")
            import traceback
            traceback.print_exc()
        finally:
            await engine.dispose()

if __name__ == "__main__":
    asyncio.run(test())
