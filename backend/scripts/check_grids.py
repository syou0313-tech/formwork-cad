import asyncio
import sys
import os
import logging
from sqlalchemy import select, func

# Ensure path is set up correctly
sys.path.append('/app')

from src.db.session import async_session_maker
from src.db.models import Grid, Project, Member

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("CheckGrids")

async def main():
    async with async_session_maker() as db:
        # Check Project
        res_proj = await db.execute(select(Project).limit(1))
        project = res_proj.scalars().first()
        if not project:
            logger.error("No project found.")
            return

        # Count Grids
        res_grids = await db.execute(select(func.count(Grid.id)).where(Grid.floor_id.in_(
            select(Member.floor_id).where(Member.floor_id != None) # Only relevant floors
        )))
        grid_count = res_grids.scalar()
        
        # Check if Members use Grids (if there's a relationship or coordinate match)
        # Assuming current logic relies on 'grid_id' FK or just geometry. 
        # Checking if grid_id is populated in members (if column exists, based on models.py)
        # Note: models.py Line 198: # members = relationship("Member", back_populates="grid") # Ambiguous
        # The code viewed earlier didn't show 'grid_id' on Member model explicitly in the snippet, 
        # but I should check if 'grid_id' column exists in member table via reflection or just count members with grid_id if model supports it.
        # Wait, previous conversation mentioned "Schema Update And Grid Registration".
        # Let's just check Grid count first.
        
        logger.info(f"Project: {project.name}")
        logger.info(f"Total Grids in Database: {grid_count}")

if __name__ == "__main__":
    asyncio.run(main())
