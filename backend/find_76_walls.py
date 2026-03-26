
import asyncio
import sys
import os
sys.path.append(os.getcwd())

from src.db.session import async_session_maker
from src.db.models import Project, Member, Floor
from sqlalchemy import select, func

async def find_76():
    async with async_session_maker() as db:
        res = await db.execute(select(Project))
        projects = res.scalars().all()
        for p in projects:
            res_c = await db.execute(select(func.count(Member.id)).where(Member.floor_id.in_(select(Floor.id).where(Floor.project_id == p.id)), Member.type == 'WAL'))
            count = res_c.scalar()
            print(f"Project: {p.name} ({p.id}) | Wall Count: {count}")
            if count == 76:
                print(">>> FOUND TARGET PROJECT! <<<")

if __name__ == "__main__":
    asyncio.run(find_76())
