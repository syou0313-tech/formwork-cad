
import asyncio
import sys
import os
sys.path.append(os.getcwd())

from src.db.session import async_session_maker
from src.db.models import Project, Member, Floor
from sqlalchemy import select, func

async def audit():
    async with async_session_maker() as db:
        res = await db.execute(select(Project).where(Project.name.like('%新栄1丁目%')))
        projects = res.scalars().all()
        if not projects:
            print("Project not found")
            return
            
        for proj in projects:
            print(f"\nAudit for Project: {proj.name} ({proj.id})")
            res_f = await db.execute(select(Floor).where(Floor.project_id == proj.id))
            floors = res_f.scalars().all()
            total_p = 0
            calc_p = 0
            for f in floors:
                m_count = (await db.execute(select(func.count(Member.id)).where(Member.floor_id == f.id))).scalars().one()
                m_calc = (await db.execute(select(func.count(Member.id)).where(Member.floor_id == f.id, Member.formwork_area_sfcgal > 0))).scalars().one()
                total_p += m_count
                calc_p += m_calc
                print(f"  Floor: {f.name} | Total: {m_count} | Calculated: {m_calc}")
            print(f"Summary: {calc_p}/{total_p} members have calculated areas.")

if __name__ == "__main__":
    asyncio.run(audit())
