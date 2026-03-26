
import asyncio
import sys
import os
sys.path.append(os.getcwd())

from src.db.session import async_session_maker
from src.db.models import Member, Floor, Project
from sqlalchemy import select, func

async def audit():
    async with async_session_maker() as db:
        proj = (await db.execute(select(Project).where(Project.name.like('%新栄1丁目%')))).scalars().first()
        if not proj:
            print("Project not found")
            return
            
        print(f"=== Wall Data Audit: {proj.name} ===")
        
        # Count by label
        res = await db.execute(
            select(Member.name, func.count(Member.id))
            .where(Member.floor_id.in_(select(Floor.id).where(Floor.project_id == proj.id)), Member.type == 'WAL')
            .group_by(Member.name)
            .order_by(func.count(Member.id).desc())
        )
        data = res.all()
        total = sum(d[1] for d in data)
        print(f"\nTotal Walls in DB: {total}")
        print("\n[Wall Name Breakdown]")
        for name, count in data:
            print(f"- {name:5}: {count}")

        # Check for multiple "Projects" with same name
        res_proj = await db.execute(select(Project).where(Project.name.like('%新栄1丁目%')))
        projs = res_proj.scalars().all()
        print(f"\n[Projects with similar name]")
        for p in projs:
            res_c = await db.execute(select(func.count(Member.id)).where(Member.floor_id.in_(select(Floor.id).where(Floor.project_id == p.id))))
            count = res_c.scalar()
            print(f"- ID: {p.id} | Name: {p.name} | Total Members: {count}")

if __name__ == "__main__":
    if sys.platform == "win32":
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
    asyncio.run(audit())
