
import asyncio
import sys
import logging
from sqlalchemy import select

sys.path.append('/app')
from src.db.session import async_session_maker
from src.db.models import Member, Project

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("CheckMembers")

async def main():
    async with async_session_maker() as db:
        # Get Latest Project
        res_proj = await db.execute(select(Project).order_by(Project.created_at.desc()))
        project = res_proj.scalars().first()
        
        if not project:
            logger.error("No project found")
            return

        logger.info(f"Checking Project: {project.name} ({project.id})")

        stmt = select(Member).join(Member.floor).where(Member.name.contains("G1"), Member.floor.has(project_id=project.id))
        res = await db.execute(stmt)
        members = res.scalars().all()
        
        logger.info(f"Found {len(members)} members matching 'G1' in this project")
        for m in members:
            logger.info(f"{m.name}: Width={m.width}, Depth={m.depth}, Z={m.pos_z}")

if __name__ == "__main__":
    asyncio.run(main())
