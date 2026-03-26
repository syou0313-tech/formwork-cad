
import asyncio
import sys
import os
sys.path.append(os.getcwd())

from src.db.session import async_session_maker
from src.db.models import Member, Project
from sqlalchemy import select

async def search():
    async with async_session_maker() as db:
        res = await db.execute(select(Member))
        members = res.scalars().all()
        for m in members:
            # Search for 6% related values
            if m.formwork_area and abs(m.formwork_area - 0.06) < 0.1:
                print(f"Area match: {m.id} | {m.name} | {m.formwork_area}")
            if m.review_reason and "6%" in m.review_reason:
                print(f"Reason match: {m.id} | {m.name} | {m.review_reason}")
                
        # Also check projects
        res_p = await db.execute(select(Project))
        projects = res_p.scalars().all()
        for p in projects:
            if "6%" in p.name or "6%" in (p.description or ""):
                print(f"Project match: {p.id} | {p.name}")

if __name__ == "__main__":
    asyncio.run(search())
