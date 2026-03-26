
import asyncio
import sys
import os
sys.path.append(os.getcwd())

from src.db.session import async_session_maker
from src.db.models import Project, Member, Floor
from sqlalchemy import select, or_

async def find_failed_walls():
    async with async_session_maker() as db:
        proj = (await db.execute(select(Project).where(Project.name.like('%新栄1丁目%')))).scalars().first()
        if not proj:
            print("Project not found")
            return

        res = await db.execute(
            select(Member, Floor.name.label("floor_name"))
            .join(Floor, Member.floor_id == Floor.id)
            .where(
                Floor.project_id == proj.id,
                Member.type == 'WAL',
                or_(
                    Member.formwork_area_sfcgal == 0,
                    Member.formwork_area_sfcgal.is_(None)
                )
            )
        )
        walls = res.all()
        
        print(f"--- FAILED/UNSET WALLS (Total: {len(walls)}) ---")
        for m, f_name in walls:
            val = m.formwork_area_sfcgal
            print(f"Floor: {f_name} | Name: {m.name:5} | Area_sfcgal: {val} | ID: {m.id}")

if __name__ == "__main__":
    asyncio.run(find_failed_walls())
