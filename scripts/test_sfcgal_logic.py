import asyncio
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy import text, select
import sys
import os

# Add backend to path
sys.path.append(os.path.join(os.path.dirname(__file__), '../backend'))

from src.services.spatial_calculation_service import SpatialCalculationService
from src.db.models import Project

DATABASE_URL = "postgresql+asyncpg://postgres:postgres@localhost:5432/formwork"

async def main():
    engine = create_async_engine(DATABASE_URL)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    
    async with async_session() as session:
        # Get first project
        result = await session.execute(select(Project))
        project = result.scalars().first()
        
        if not project:
            print("No project found. Run seed_test_data.py first.")
            return

        print(f"Testing SFCGAL Logic for Project: {project.name} ({project.id})")
        
        # 1. Generate Solids
        print("Generating Solids...")
        count = await SpatialCalculationService.generate_solids(session, project.id)
        print(f"Generated {count} solids.")
        
        # 2. Verify some solids
        res = await session.execute(text("SELECT type, ST_AsText(solid_geometry) FROM members WHERE floor_id IN (SELECT id FROM floors WHERE project_id = :pid) LIMIT 3"), {"pid": project.id})
        for row in res.fetchall():
            print(f"  {row.type}: {str(row[1])[:50]}...")

        # 3. Calculate Net Geometries (Winning/Losing)
        print("Calculating Net Geometries (Boolean Subtraction)...")
        updated = await SpatialCalculationService.calculate_net_geometries(session, project.id)
        print(f"Updated {updated} members with boolean logic.")
        
        # 4. Verify result - Check volume?
        # Compare volume of a Beam before and after
        # Find a beam that intersects a column
        print("\nVerifying Beam Subtraction:")
        sql_check = text("""
            SELECT 
                m.name, 
                ST_Volume(m.solid_geometry) as raw_vol, 
                ST_Volume(m.net_geometry) as net_vol
            FROM members m
            JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = :pid AND m.type = 'BEM'
            AND ST_Volume(m.solid_geometry) > ST_Volume(m.net_geometry)
            LIMIT 5
        """)
        
        if not rows:
            print("No beams found with reduced volume (No intersection?).")
        else:
            for row in rows:
                print(f"  Result: {row.name} Raw={row.raw_vol:.3f} Net={row.net_vol:.3f} Diff={row.raw_vol - row.net_vol:.3f}")
                
        # 5. Calculate Formwork Quantities
        print("\nCalculating Formwork Quantities...")
        quantities = await SpatialCalculationService.calculate_quantities(session, project.id)
        print(f"Calculated quantities for {len(quantities)} members.")
        
        # Verify a few
        limit = 0
        for mid, data in quantities.items():
            if limit > 5: break
            print(f"  {mid}: Area={data['formwork_area']:.3f} m2")
            limit += 1

if __name__ == "__main__":
    asyncio.run(main())
