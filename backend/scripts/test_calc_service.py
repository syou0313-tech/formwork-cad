import asyncio
import logging
import sys
import os

# Setup Path
sys.path.append(os.getcwd())

from src.db.session import async_session_maker
from src.services.spatial_calculation_service import SpatialCalculationService
from sqlalchemy import text

# Logging
logging.basicConfig(level=logging.WARNING)
logger = logging.getLogger(__name__)

async def run_test():
    async with async_session_maker() as db:
        try:
            # 1. Get Project ID (AI Analysis)
            # Use strict name matching to find the registered project
            res = await db.execute(text("SELECT id FROM projects WHERE name LIKE '%新栄1丁目%' LIMIT 1"))
            project_id = res.scalar()
            
            if not project_id:
                print("❌ No Project Found! Did migration/seed run?")
                return

            print(f"✅ Found Project ID: {project_id}")

            # 2. Run Generation (2D)
            print("🚀 Running generate_polygons...")
            c1 = await SpatialCalculationService.generate_polygons_from_params(db, project_id)
            print(f"   -> Generated {c1} polygons")

            # 3. Run Solids (3D)
            print("🚀 Running generate_solids...")
            c2 = await SpatialCalculationService.generate_solids(db, project_id)
            print(f"   -> Generated {c2} solids")
            
            # 4. Run Net Geometry (Conflict Resolution)
            print("🚀 Running calculate_net_geometries...")
            c3 = await SpatialCalculationService.calculate_net_geometries(db, project_id)
            print(f"   -> Processed {c3} conflict resolutions")

            # 5. Run Quantities (Formwork Area)
            print("🚀 Running calculate_quantities...")
            c4 = await SpatialCalculationService.calculate_quantities(db, project_id)
            print(f"   -> Calculated areas for {c4} members")

            print("\n🎉 SUCCESS: SpatialCalculationService ran without error!")
            
        except Exception as e:
            print(f"\n❌ FAILED with Error: {e}")
            import traceback
            traceback.print_exc()

if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(run_test())
