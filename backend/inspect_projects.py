
import asyncio
import sys
import os
sys.path.append(os.getcwd())

from src.db.session import async_session_maker
from src.db.models import Project, Member, Floor
from sqlalchemy import select, func

async def inspect():
    async with async_session_maker() as db:
        res = await db.execute(select(Project).order_by(Project.created_at))
        projects = res.scalars().all()
        print(f"{'ID':38} | {'Name':30} | {'Created':20} | {'Members':7}")
        print("-" * 105)
        for p in projects:
            res_c = await db.execute(select(func.count(Member.id)).where(Member.floor_id.in_(select(Floor.id).where(Floor.project_id == p.id))))
            count = res_c.scalar()
            print(f"{str(p.id):38} | {p.name:30} | {str(p.created_at):20} | {count:7}")

if __name__ == "__main__":
    asyncio.run(inspect())
