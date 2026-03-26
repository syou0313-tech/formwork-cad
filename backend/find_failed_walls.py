
import asyncio
import sys
import os
sys.path.append(os.getcwd())

from src.db.session import async_session_maker
from src.db.models import Project, Member, Floor
from sqlalchemy import select, and_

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
                Member.formwork_area_sfcgal == 0
            )
        )
        walls = res.all()
        
        print(f"--- FAILED WALLS (Total: {len(walls)}) ---")
        for m, f_name in walls:
            print(f"Floor: {f_name} | Name: {m.name:5} | ID: {m.id}")
            # Check for error messages if any (though currently integrity_message might be empty)
            if m.integrity_message:
                print(f"  Integrity: {m.integrity_message}")

if __name__ == "__main__":
    asyncio.run(find_failed_walls())
