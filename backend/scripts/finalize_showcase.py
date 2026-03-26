
import asyncio
import sys
import os
from sqlalchemy import select, text
from uuid import UUID

# パス解決
sys.path.append(os.path.join(os.path.dirname(__file__), ".."))

from src.db.session import get_db_session
from src.db.models import Project
from src.services.spatial_calculation_service import SpatialCalculationService
from src.services.calculation_service import CalculationService

PROJECT_NAME = "Antigravity Showcase (High Density)"

async def main():
    print(f"=== Antigravity: Finalizing Showcase Data (3D Gen & Calc) ===")
    
    async with get_db_session() as db:
        # 1. Get Project
        result = await db.execute(select(Project).where(Project.name == PROJECT_NAME))
        project = result.scalar_one_or_none()
        
        if not project:
            print("Project not found!")
            return

        print(f"Target Project: {project.id}")

        # 2. Populate 2D Geometry (Pre-requisite for 3D)
        # Assuming no rotation for now. 
        # Create Polygon from Center(pos_x, pos_y) and Width/Depth.
        # ST_MakeEnvelope(xmin, ymin, xmax, ymax, srid)
        print("1. Generating 2D Geometries from Parameters...")
        sql_2d = text("""
            UPDATE members
            SET geometry = ST_SetSRID(ST_MakeEnvelope(
                (pos_x - COALESCE(width, 0.5)/2), 
                (pos_y - COALESCE(depth, 0.5)/2), 
                (pos_x + COALESCE(width, 0.5)/2), 
                (pos_y + COALESCE(depth, 0.5)/2)
            ), 0)
            FROM floors f
            WHERE members.floor_id = f.id 
              AND f.project_id = :project_id
              AND (members.geometry IS NULL OR ST_IsEmpty(members.geometry))
        """)
        res = await db.execute(sql_2d, {"project_id": project.id})
        print(f"   -> Updated {res.rowcount} members with 2D geometry.")
        await db.commit()

        # 3. Generate 3D Solids
        print("2. Generating 3D Solids...")
        count_solids = await SpatialCalculationService.generate_solids(db, project.id)
        print(f"   -> Generated {count_solids} solids.")

        # 4. Calculate Net Geometries (Intersections)
        print("3. Calculating Net Geometries (Boolean Operations)...")
        # Note: This might take time
        updated_net = await SpatialCalculationService.calculate_net_geometries(db, project.id)
        print(f"   -> Updated {updated_net} net geometries.")

        # 5. Calculate Quantities
        print("4. Calculating Formwork Quantities...")
        updated_qty = await SpatialCalculationService.calculate_quantities(db, project.id)
        print(f"   -> Calculated quantities for {updated_qty} members.")

        # 6. Aggregate Results
        print("5. Aggregating Final Results...")
        # Since we are running the script directly, we can just print the result or let the service save history
        # We manually call the aggregation to print here
        
        summary = await CalculationService.calculate_project_formwork(db, project.id)
        
        print("\n=== FINAL CALCULATION RESULT ===")
        print(f"Total Formwork Area: {summary['total_formwork_area']:.2f} m2")
        print(f"Total Concrete Vol : {summary['total_concrete_volume']:.2f} m3")
        
        print("\nBy Floor:")
        for floor_name, data in summary['by_floor'].items():
            print(f"  {floor_name}: Area={data['formwork']:.2f}, Vol={data['concrete']:.2f}")
            
        print("\nBy Type:")
        for type_name, data in summary['by_type'].items():
            print(f"  {type_name}: Area={data['formwork']:.2f}, Vol={data['concrete']:.2f}")

        # Check for success
        if summary['total_formwork_area'] > 0:
            print("\nSUCCESS: Non-zero formwork area calculated!")
        else:
            print("\nWARNING: Formwork area is still zero. Check logic.")

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
