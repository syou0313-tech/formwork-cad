
import asyncio
import os
import sys
from sqlalchemy import text

sys.path.append(os.path.join(os.getcwd(), 'backend'))
from app.db.database import async_session_maker

async def ensure():
    pid = '00000000-0000-0000-0000-000000000000'
    async with async_session_maker() as s:
        r = (await s.execute(text(f"SELECT COUNT(*) FROM projects WHERE id='{pid}'"))).scalar()
        print(f"Project {pid} exists: {r>0}")
        if r == 0:
            print("Creating project...")
            await s.execute(text(f"INSERT INTO projects (id, title, status, created_at, updated_at) VALUES ('{pid}', 'Rescued Project', 'active', now(), now())"))
            await s.commit()
            print("Project Created!")

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(ensure())
