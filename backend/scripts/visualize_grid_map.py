import asyncio
import sys
import logging

# Set path BEFORE imports
sys.path.append('/app')

from sqlalchemy import text, select
from src.db.session import async_session_maker
from src.db.models import Project

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("GridMap")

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
        if not project: return

        # Get 2F Floor
        floor = next((f for f in project.floors if f.name == '2F'), None)
        if not floor: return

        # Get Grids
        stmt_x = text("SELECT label, coordinate FROM grids WHERE floor_id = :fid AND axis_type = 'X' ORDER BY coordinate")
        stmt_y = text("SELECT label, coordinate FROM grids WHERE floor_id = :fid AND axis_type = 'Y' ORDER BY coordinate")
        
        grids_x = (await db.execute(stmt_x, {"fid": floor.id})).fetchall()
        grids_y = (await db.execute(stmt_y, {"fid": floor.id})).fetchall()

        # Get Columns
        stmt_col = text("SELECT name, pos_x, pos_y FROM members WHERE floor_id = :fid AND type = 'COL'")
        cols = (await db.execute(stmt_col, {"fid": floor.id})).fetchall()

        # Build Map
        logger.info(f"--- Grid Layout Analysis for {floor.name} ---")
        logger.info(f"X-Axis Grids: {len(grids_x)} lines ({', '.join([g.label for g in grids_x])})")
        logger.info(f"Y-Axis Grids: {len(grids_y)} lines ({', '.join([g.label for g in grids_y])})")
        logger.info(f"Potential Intersections: {len(grids_x) * len(grids_y)}")
        logger.info(f"Detected Columns: {len(cols)}")

        # Visualize Intersection Occupancy
        header = "      " + "  ".join([f"{gx.label:>4}" for gx in grids_x])
        logger.info(header)
        logger.info("-" * len(header))

        for gy in reversed(grids_y): # Top to Bottom
            row_str = f"{gy.label:>4} |"
            for gx in grids_x:
                # Check if col exists near intersection
                found = False
                for c in cols:
                    dx = abs(c.pos_x - gx.coordinate)
                    dy = abs(c.pos_y - gy.coordinate)
                    if dx < 0.5 and dy < 0.5: # 500mm tolerance
                        row_str += "  [C] "
                        found = True
                        break
                
                if not found:
                    row_str += "   .  "
            
            logger.info(row_str)

if __name__ == "__main__":
    asyncio.run(main())
