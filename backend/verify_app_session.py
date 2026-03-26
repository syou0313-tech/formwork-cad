
import asyncio
import sys
import uuid
import os

# Set up path to allow imports from src
sys.path.append(os.path.join(os.path.dirname(__file__), '.'))

from src.db.session import async_session_maker
from sqlalchemy import text

async def test():
    print("Testing SUCCESSFUL SQLAlchemy Async INSERT (Using App Session)...")
    
    async with async_session_maker() as session:
        try:
            print("Step 1: INSERT with Unique ID")
            org_id = uuid.uuid4()
            # ID is UUID object this time
            await session.execute(text("INSERT INTO organizations (id, name) VALUES (:id, :name)"), {"id": org_id, "name": f"App Session Org {str(org_id)[:8]}"})
            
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

if __name__ == "__main__":
    asyncio.run(test())
