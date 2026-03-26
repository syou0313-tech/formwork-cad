import asyncio
import sys
import os

# Ensure backend directory is in python path
sys.path.append(os.path.join(os.getcwd(), "backend"))

from app.db.database import async_session_maker
from app.models.application import Project
from app.models.spatial import SpatialColumn, SpatialBeam, SpatialWall, SpatialSlab
from sqlalchemy import select, func

async def list_projects_and_counts():
    async with async_session_maker() as db:
        stmt = select(Project)
        result = await db.execute(stmt)
        projects = result.scalars().all()
        
        print(f"{'Project ID':<36} | {'Name':<30} | {'Col':<3} | {'Beam':<4} | {'Wall':<4} | {'Slab':<4}")
        print("-" * 100)
        
        for p in projects:
            col_count = await db.scalar(select(func.count(SpatialColumn.id)).where(SpatialColumn.project_id == p.id))
            beam_count = await db.scalar(select(func.count(SpatialBeam.id)).where(SpatialBeam.project_id == p.id))
            wall_count = await db.scalar(select(func.count(SpatialWall.id)).where(SpatialWall.project_id == p.id))
            slab_count = await db.scalar(select(func.count(SpatialSlab.id)).where(SpatialSlab.project_id == p.id))
            
            print(f"{str(p.id):<36} | {p.name[:30]:<30} | {col_count:<3} | {beam_count:<4} | {wall_count:<4} | {slab_count:<4}")

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(list_projects_and_counts())
