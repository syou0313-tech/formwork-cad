import asyncio
import sys
import logging
import uuid

# Ensure path is set up correctly BEFORE importing src
sys.path.append('/app')

from sqlalchemy import select
from src.db.session import async_session_maker
from src.db.models import Project, Member

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("InsertDummy")

from sqlalchemy.orm import selectinload

async def main():
    async with async_session_maker() as db:
        # Get latest project with floors
        result = await db.execute(
            select(Project)
            .options(selectinload(Project.floors))
            .order_by(Project.created_at.desc())
        )
        project = result.scalars().first()
        
        if not project:
            return

        # Get 2F floor
        floor = next((f for f in project.floors if f.name == '2F'), project.floors[0])
        
        # Insert Dummy Garbage
        dummy = Member(
            id=uuid.uuid4(),
            floor_id=floor.id,
            type='OTH',
            name='AI_DEBRIS_01',
            pos_x=10.0, pos_y=10.0, pos_z=0.0,
            width=0.5, depth=0.5, height=0.5,
            integrity_status='IGNORED',
            integrity_message='Low confidence debris'
        )
        db.add(dummy)
        await db.commit()
        logger.info(f"Inserted Dummy Garbage: {dummy.id}")

if __name__ == "__main__":
    asyncio.run(main())
