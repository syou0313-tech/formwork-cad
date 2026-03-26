
import asyncio
import os
import sys
from uuid import UUID

# Add backend/src to path
sys.path.append(os.path.join(os.path.dirname(__file__), '..'))

from src.db.session import get_db_session
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2

from sqlalchemy import select
from src.db.models import Project

async def get_latest_project_id(db):
    result = await db.execute(select(Project.id).limit(1))
    return result.scalar_one_or_none()

async def run():
    async with get_db_session() as db:
        PROJECT_ID = await get_latest_project_id(db)
        if not PROJECT_ID:
            print("No project found.")
            return

        print(f"Running Formwork Calculation for {PROJECT_ID}...")
        try:
            count = await SpatialCalculationServiceV2.calculate_formwork_areas(db, PROJECT_ID)
            print(f"Updated {count} members.")
        except Exception as e:
            print(f"Error: {e}")
            import traceback
            traceback.print_exc()

if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(run())
