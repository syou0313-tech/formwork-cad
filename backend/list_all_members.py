
import asyncio
import sys
import os
sys.path.append(os.getcwd())

from src.db.session import async_session_maker
from src.db.models import Member, Floor, Project
from sqlalchemy import select

async def list_members():
    async with async_session_maker() as db:
        proj = (await db.execute(select(Project).where(Project.name.like('%新栄1丁目%')))).scalars().first()
        if not proj:
            print("Project not found")
            return
            
        print(f"Project: {proj.name}")
        res = await db.execute(select(Member).where(Member.floor_id.in_(select(Floor.id).where(Floor.project_id == proj.id))))
        members = res.scalars().all()
        print(f"Total Members: {len(members)}")
        
        counts = {}
        for m in members:
            counts[m.type] = counts.get(m.type, 0) + 1
            
        for t, c in counts.items():
            print(f"Type {t}: {c}")

        print("\n[Wall List (First 200)]")
        walls = [m for m in members if m.type == 'WAL']
        for i, w in enumerate(walls[:200]):
            print(f"{i+1:3}: Name: {w.name:10} | Area: {w.formwork_area_sfcgal}")

if __name__ == "__main__":
    if sys.platform == "win32":
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
    asyncio.run(list_members())
