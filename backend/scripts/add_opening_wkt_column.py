import sys
import os
sys.path.append(os.getcwd())

import asyncio
import logging
from sqlalchemy import text
from src.db.session import async_session_maker

# Setup logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

async def add_geometry_wkt_column():
    """
    openingsテーブルにgeometry_wktカラムを追加する
    """
    async with async_session_maker() as session:
        try:
            logger.info("Adding geometry_wkt column to openings table...")
            
            # Check if column exists
            check_sql = text("SELECT column_name FROM information_schema.columns WHERE table_name='openings' AND column_name='geometry_wkt'")
            result = await session.execute(check_sql)
            if result.fetchone():
                logger.info("geometry_wkt column already exists. Skipping.")
                return

            # Add column
            # using TEXT type for WKT to accommodate any geometry type (likely POLYHEDRALSURFACE Z)
            alter_sql = text("ALTER TABLE openings ADD COLUMN geometry_wkt TEXT NULL")
            await session.execute(alter_sql)
            await session.commit()
            logger.info("Successfully added geometry_wkt column.")
            
        except Exception as e:
            logger.error(f"Error adding column: {e}")
            await session.rollback()
            raise e

if __name__ == "__main__":
    asyncio.run(add_geometry_wkt_column())
