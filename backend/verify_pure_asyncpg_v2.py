
import asyncio
import sys
import uuid
import asyncpg

if sys.platform == 'win32':
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

DATABASE_URL = "postgresql://postgres:postgres@127.0.0.1:5432/formwork"

async def test_conn():
    print("Testing Raw asyncpg (Unique INSERT)...")
    try:
        conn = await asyncpg.connect(DATABASE_URL)
        print("Connected.")
        
        org_id = str(uuid.uuid4())
        print(f"Running INSERT for {org_id}...")
        await conn.execute("INSERT INTO organizations (id, name) VALUES ($1, $2)", org_id, f"Pure asyncpg Org {org_id[:8]}")
        print("INSERT OK.")
        
        # Verify
        res = await conn.fetchval("SELECT name FROM organizations WHERE id = $1", org_id)
        print(f"Verified from DB: {res}")
        
        await conn.close()
        print("SUCCESS")
    except Exception as e:
        print(f"Error: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    asyncio.run(test_conn())
