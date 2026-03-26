
import asyncio
import os
import sys
from sqlalchemy import text

sys.path.append(os.path.join(os.getcwd(), 'backend'))
from app.db.database import async_session_maker

async def verify():
    async with async_session_maker() as s:
        target = '00000000-0000-0000-0000-000000000000'
        c = (await s.execute(text(f"SELECT COUNT(*) FROM spatial_columns WHERE project_id='{target}'"))).scalar()
        w = (await s.execute(text(f"SELECT COUNT(*) FROM spatial_walls WHERE project_id='{target}'"))).scalar()
        sl = (await s.execute(text(f"SELECT COUNT(*) FROM spatial_slabs WHERE project_id='{target}'"))).scalar()
        print(f"✅ DB Counts -> Cols: {c}, Walls: {w}, Slabs: {sl} (Total: {c+w+sl})")

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(verify())
