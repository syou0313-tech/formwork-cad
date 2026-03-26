
import asyncio
import sys
import os
sys.path.append(os.getcwd())

from src.db.session import async_session_maker
from src.db.models import Project, Member, Floor
from sqlalchemy import select, and_

async def find_remaining():
    async with async_session_maker() as db:
        # Find project
        proj = (await db.execute(select(Project).where(Project.name.like('%新栄1丁目%')))).scalars().first()
        if not proj:
            print("Project not found")
            return

        # Find members with no area calculation
        res = await db.execute(
            select(Member, Floor.name.label("floor_name"))
            .join(Floor, Member.floor_id == Floor.id)
            .where(
                Floor.project_id == proj.id,
                and_(
                    Member.type != 'grid_line',
                    Member.formwork_area_sfcgal == 0
                )
            )
        )
        members = res.all()
        
        print(f"--- Remaining Members for {proj.name} ---")
        for m, f_name in members:
            print(f"Floor: {f_name} | Type: {m.type} | Name: {m.name} | ID: {m.id}")
            # Check if geometry is set
            if not m.geometry:
                print(f"  [WARN] Missing Geometry for {m.name}")
            if not m.solid_geometry:
                print(f"  [WARN] Missing Solid Geometry for {m.name}")

if __name__ == "__main__":
    asyncio.run(find_remaining())
