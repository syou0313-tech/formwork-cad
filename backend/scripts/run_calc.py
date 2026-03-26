
import asyncio
import sys
import os
import json
from sqlalchemy import select
from uuid import UUID

# パス解決
sys.path.append(os.path.join(os.path.dirname(__file__), ".."))

from src.db.session import get_db_session
from src.db.models import Project
from src.services.calculation_service import CalculationService
from src.services.spatial_calculation_service import SpatialCalculationService

PROJECT_NAME = "Antigravity Showcase (High Density)"

async def main():
    print(f"=== Antigravity: Running Calculation for {PROJECT_NAME} ===")

    async with get_db_session() as db:
        # 1. Find Project
        result = await db.execute(select(Project).where(Project.name == PROJECT_NAME))
        project = result.scalar_one_or_none()
        
        if not project:
            print("Project not found. Run seed script first.")
            return

        print(f"Project found: {project.id}")

        # 2. Geometric Calculation (The "Complex" part)
        try:
            print("1. Calculating Net Geometries (Intersections)...")
            net_count = await SpatialCalculationService.calculate_net_geometries(db, project.id)
            print(f"   -> Computed net geometry for {net_count} members.")

            print("2. Calculating Formwork Quantities (SFCGAL)...")
            qty_count = await SpatialCalculationService.calculate_quantities(db, project.id)
            print(f"   -> Computed quantities for {qty_count} members.")

            # 3. Aggregation & History
            print("3. Aggregating Results...")
            result = await CalculationService.calculate_project_formwork(db, project.id)
            
            print("\n=== Calculation Result ===")
            print(f"Total Formwork Area: {result['total_formwork_area']:,.2f} m2")
            print(f"Total Concrete Vol : {result['total_concrete_volume']:,.2f} m3")
            print("\nBy Floor:")
            for fl, vals in result['by_floor'].items():
                print(f"  {fl}: Area={vals['formwork']:.2f}, Vol={vals['concrete']:.2f}")
            
            print("\nBy Type:")
            for tp, vals in result['by_type'].items():
                print(f"  {tp}: Area={vals['formwork']:.2f}, Vol={vals['concrete']:.2f}")

            print("\nCalculation History Saved.")

        except Exception as e:
            print(f"Error during calculation: {e}")
            import traceback
            traceback.print_exc()

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
