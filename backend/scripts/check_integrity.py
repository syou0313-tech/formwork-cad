import asyncio
import sys
import logging
from uuid import UUID
from sqlalchemy import text, select

# Ensure path is set up correctly
sys.path.append('/app')

from src.db.session import async_session_maker
from src.db.models import Project

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("CheckIntegrity")

async def main():
    async with async_session_maker() as db:
        # Get the latest project
        result = await db.execute(select(Project).order_by(Project.created_at.desc()))
        project = result.scalars().first()
        
        if not project:
            logger.error("No project found.")
            return

        logger.info(f"Checking Integrity for Project: {project.name}")
        
        sql = text("""
            SELECT type, integrity_status, count(*) 
            FROM members 
            JOIN floors ON members.floor_id = floors.id
            WHERE floors.project_id = :pid
            GROUP BY type, integrity_status
            ORDER BY type, integrity_status
        """)
        
        res = await db.execute(sql, {"pid": project.id})
        rows = res.fetchall()
        
        logger.info("--- Member Counts by Type & Status ---")
        for row in rows:
            logger.info(f"Type: {row.type:<5} Status: {row.integrity_status:<10} Count: {row.count}")

if __name__ == "__main__":
    asyncio.run(main())
