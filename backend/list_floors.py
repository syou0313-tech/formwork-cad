
import asyncio
import sys
import os
sys.path.append(os.getcwd())

from src.db.session import async_session_maker
from src.db.models import Floor, Project
from sqlalchemy import select

async def run():
    async with async_session_maker() as db:
        proj = (await db.execute(select(Project).where(Project.name.like('%新栄1丁目%')))).scalars().first()
        if not proj: return
        res = await db.execute(select(Floor).where(Floor.project_id == proj.id))
        for f in res.scalars().all():
            print(f'Floor Name: {f.name} | Elevation: {f.elevation}')

if __name__ == "__main__":
    asyncio.run(run())
