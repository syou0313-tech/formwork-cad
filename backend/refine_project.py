
import asyncio
import sys
import os
sys.path.append(os.getcwd())

from src.db.session import async_session_maker
from src.db.models import Project, Member, Floor
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2
from sqlalchemy import select

async def main():
    async with async_session_maker() as db:
        proj = (await db.execute(select(Project).where(Project.name.like('%新栄1丁目%')))).scalars().first()
        if not proj:
            print("Project not found")
            return

        print(f"=== Refining Project: {proj.name} ===")
        
        # 1. Apply Nudge (Auto-Healing)
        # This will snap members to grid and align dimensions.
        print("1. Applying Nudge (Auto-Healing)...")
        snapped = await SpatialCalculationServiceV2.apply_nudge(db, proj.id)
        print(f"   Done: {snapped} members refined.")

        # 2. Run Full Calculation with Rule 9.1
        print("2. Running Full Formwork Calculation (SFCGAL v4.0)...")
        stats = await SpatialCalculationServiceV2.calculate_formwork_areas(db, proj.id)
        print(f"   Done: {stats}")

if __name__ == "__main__":
    asyncio.run(main())
