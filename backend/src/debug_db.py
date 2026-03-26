
import asyncio
import logging
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

from src.db.models import Project, Member
from src.config import settings

async def check():
    db_url = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(db_url)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with async_session() as db:
        # Get latest project
        stmt = select(Project).order_by(Project.created_at.desc()).limit(1)
        project = (await db.execute(stmt)).scalars().first()
        
        if not project:
            print("No project found.")
            return

        print(f"Project: {project.name} (ID: {project.id})")
        
        # Count members by type
        stmt = select(Member.type, func.count(Member.id)).join(Member.floor).where(Member.floor.has(project_id=project.id)).group_by(Member.type)
        res = (await db.execute(stmt)).all()
        
        print("Member Counts:")
        for r in res:
            print(f"  {r[0]}: {r[1]}")

        # Check Geometry Status
        stmt_geom = select(func.count(Member.id)).join(Member.floor).where(
            Member.floor.has(project_id=project.id),
            Member.geometry.is_not(None)
        )
        geom_count = (await db.execute(stmt_geom)).scalar()
        print(f"Members with Geometry: {geom_count}")

        stmt_null = select(func.count(Member.id)).join(Member.floor).where(
            Member.floor.has(project_id=project.id),
            Member.geometry.is_(None)
        )
        null_count = (await db.execute(stmt_null)).scalar()
        print(f"Members WITHOUT Geometry: {null_count}")

        # Check Net Geometry Status (Critical for changes)
        stmt_net = select(func.count(Member.id)).join(Member.floor).where(
            Member.floor.has(project_id=project.id),
            Member.net_geometry.is_not(None)
        )
        net_count = (await db.execute(stmt_net)).scalar()
        print(f"Members with Net Geometry (Calculated): {net_count}")
        
        # Check specific OTH members (Ditch, Fukashi)
        stmt = select(Member).join(Member.floor).where(Member.floor.has(project_id=project.id)).where(Member.type.in_(['OTH', 'PAR'])).limit(10)
        others = (await db.execute(stmt)).scalars().all()
        
        print("\nSample Details (OTH/PAR):")
        for m in others:
            print(f"  {m.name} ({m.type}): W={m.width}, H={m.height}, D={m.depth}, Z={m.pos_z}")

if __name__ == "__main__":
    asyncio.run(check())
