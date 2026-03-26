
import asyncio
import sys
import os
sys.path.append(os.getcwd())

from src.db.session import async_session_maker
from src.db.models import Member, Floor, Project
from sqlalchemy import select

async def check():
    async with async_session_maker() as db:
        proj = (await db.execute(select(Project).where(Project.name.like('%新栄1丁目%')))).scalars().first()
        if not proj:
            print("Project not found")
            return
        res = await db.execute(select(Member).where(Member.floor_id.in_(select(Floor.id).where(Floor.project_id == proj.id)), Member.needs_review == True))
        members = res.scalars().all()
        print(f"Needs Review Count: {len(members)}")
        for m in members:
            print(f"  - {m.name} ({m.type}): {m.review_reason}")

if __name__ == "__main__":
    asyncio.run(check())
