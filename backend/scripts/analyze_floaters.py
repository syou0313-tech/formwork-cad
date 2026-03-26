import asyncio
import sys
import logging
import json
from uuid import UUID
from sqlalchemy import text, select

sys.path.append('/app')

from src.db.session import async_session_maker
from src.db.models import Project

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("AnalyzeFloater")

async def main():
    async with async_session_maker() as db:
        # Get latest project
        result = await db.execute(select(Project).order_by(Project.created_at.desc()))
        project = result.scalars().first()
        
        if not project:
            return

        logger.info(f"Analyzing Project: {project.name}")

        # Get Floating Beams (WARNING types)
        sql_floaters = text("""
            SELECT members.id, members.name, members.type, members.pos_x, members.pos_y 
            FROM members 
            JOIN floors ON members.floor_id = floors.id
            WHERE floors.project_id = :pid 
            AND members.integrity_status = 'WARNING'
            AND members.type IN ('GIR', 'BEM')
        """)
        
        res = await db.execute(sql_floaters, {"pid": project.id})
        floaters = res.fetchall()
        
        logger.info(f"Found {len(floaters)} Floating Beams.")

        for f in floaters[:5]: # Check first 5
            logger.info(f"Checking Floater: {f.name} ({f.type}) at ({f.pos_x}, {f.pos_y})")
            
            # Find nearest COLUMN within 2.0m (Reasonable miss range)
            sql_near = text("""
                SELECT members.id, members.name, members.type, members.pos_x, members.pos_y, 
                       ST_Distance(
                           ST_MakePoint(:fx, :fy),
                           ST_MakePoint(members.pos_x, members.pos_y)
                       ) as dist
                FROM members 
                JOIN floors ON members.floor_id = floors.id
                WHERE floors.project_id = :pid
                AND members.type = 'COL'
                ORDER BY dist ASC
                LIMIT 1
            """)
            
            res_near = await db.execute(sql_near, {"pid": project.id, "fx": f.pos_x, "fy": f.pos_y})
            nearest = res_near.fetchone()
            
            if nearest:
                logger.info(f"  -> Nearest COL: {nearest.name} at ({nearest.pos_x}, {nearest.pos_y}), Dist: {nearest.dist:.3f}m")
                if nearest.dist > 1.0:
                    logger.info("  -> ⚠️  Probable MISSING COLUMN (Nearest is too far)")
                else:
                    logger.info("  -> ⚠️  Probable SNAP FAILURE (Column exists nearby)")
            else:
                logger.info("  -> ⚠️  NO COLUMNS FOUND IN PROJECT?!")

if __name__ == "__main__":
    asyncio.run(main())
