
import asyncio
import sys
import os
from sqlalchemy import select, func

# パス解決
sys.path.append(os.path.join(os.path.dirname(__file__), ".."))

from src.db.session import get_db_session
from src.db.models import Project, Floor, Member

PROJECT_NAME = "Antigravity Complex Test"

async def check_data():
    async with get_db_session() as db:
        # Find Project
        result = await db.execute(select(Project).where(Project.name == PROJECT_NAME))
        project = result.scalar_one_or_none()
        
        if not project:
            print(f"Project '{PROJECT_NAME}' NOT FOUND.")
            return

        print(f"Project Found: ID={project.id}")
        
        # Check Floors and Members
        result = await db.execute(select(Floor).where(Floor.project_id == project.id).order_by(Floor.elevation))
        floors = result.scalars().all()
        
        print(f"Total Floors: {len(floors)}")
        for f in floors:
            # Count Members
            result = await db.execute(select(func.count(Member.id)).where(Member.floor_id == f.id))
            count = result.scalar()
            print(f"  Floor: {f.name} (Elev: {f.elevation}m) -> {count} members")
            
            # Check specific member types
            result = await db.execute(select(Member.type, func.count(Member.id)).where(Member.floor_id == f.id).group_by(Member.type))
            types = result.all()
            type_str = ", ".join([f"{t[0]}:{t[1]}" for t in types])
            print(f"    Breakdown: {type_str}")

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(check_data())
