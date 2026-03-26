
import asyncio
import sys
import os
sys.path.append(os.getcwd())

from src.db.session import async_session_maker
from src.db.models import Project, Member, Floor
from sqlalchemy import select, func

async def audit_types():
    async with async_session_maker() as db:
        res = await db.execute(select(Project).where(Project.name.like('%新栄1丁目%')))
        proj = res.scalars().first()
        if not proj:
            print("Project not found")
            return
            
        print(f"Project: {proj.name}")
        res_t = await db.execute(
            select(Member.type, func.count(Member.id))
            .join(Floor, Member.floor_id == Floor.id)
            .where(Floor.project_id == proj.id)
            .group_by(Member.type)
        )
        for m_type, count in res_t.all():
            res_c = await db.execute(
                select(func.count(Member.id))
                .join(Floor, Member.floor_id == Floor.id)
                .where(Floor.project_id == proj.id, Member.type == m_type, Member.formwork_area_sfcgal > 0)
            )
            calc_count = res_c.scalars().one()
            print(f"Type: {m_type:10} | Total: {count:3} | Calculated: {calc_count:3}")

if __name__ == "__main__":
    asyncio.run(audit_types())
