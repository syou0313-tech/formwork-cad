import asyncio
import os
import sys
import logging
from sqlalchemy import text

# Suppress logging
logging.basicConfig(level=logging.ERROR)
logging.getLogger("sqlalchemy.engine").setLevel(logging.ERROR)

from src.db.session import get_db_session

async def check_status():
    async with get_db_session() as session:
        # Check Total
        result = await session.execute(text("SELECT COUNT(*) FROM members"))
        total = result.scalar()
        
        # Check Solid
        result = await session.execute(text("SELECT COUNT(*) FROM members WHERE solid_geometry IS NOT NULL"))
        solid = result.scalar()
        
        # Check Net
        result = await session.execute(text("SELECT COUNT(*) FROM members WHERE net_geometry IS NOT NULL"))
        net = result.scalar()
        
        # Check Formwork Area (BOTH Columns)
        result = await session.execute(text("SELECT COUNT(*) FROM members WHERE formwork_area_sfcgal IS NOT NULL OR formwork_area IS NOT NULL"))
        area = result.scalar()
        
        with open("geometry_status.txt", "w") as f:
            f.write(f"RESULT_TOTAL: {total}\n")
            f.write(f"RESULT_SOLID: {solid}\n")
            f.write(f"RESULT_NET: {net}\n")
            f.write(f"RESULT_AREA: {area}\n")

if __name__ == "__main__":
    try:
        if sys.platform == "win32":
            asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
        asyncio.run(check_status())
    except Exception as e:
        print(f"ERROR: {e}")

