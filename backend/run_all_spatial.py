"""
Run spatial calculation for ALL projects in the database (no matter who owns them).
"""
import asyncio
import sys
sys.path.insert(0, ".")

from src.db.session import async_session_maker
from src.services.spatial_calculation_service import SpatialCalculationService
from sqlalchemy import text

async def run_all():
    async with async_session_maker() as db:
        # Get ALL projects without any filtering
        result = await db.execute(text("""
            SELECT p.id, p.name, COUNT(m.id) as member_count
            FROM projects p
            LEFT JOIN floors f ON f.project_id = p.id
            LEFT JOIN members m ON m.floor_id = f.id
            GROUP BY p.id, p.name
            ORDER BY p.created_at DESC
        """))
        projects = result.fetchall()
        
        print(f"Found {len(projects)} projects total")
        for p in projects:
            print(f"  - {p[1][:40]}... ({p[2]} members)")
        
        for project_id, name, member_count in projects:
            if member_count == 0:
                print(f"\n=== Skipping: {name[:30]}... (no members) ===")
                continue
                
            print(f"\n=== Processing: {name[:30]}... ({member_count} members) ===")
            try:
                # Generate 2D polygons
                print("  Generating 2D Polygons...")
                await SpatialCalculationService.generate_polygons_from_params(db, project_id)
                await db.commit()
                
                # Generate solids
                print("  Generating Solids...")
                await SpatialCalculationService.generate_solids(db, project_id)
                await db.commit()
                
                # Resolve conflicts
                print("  Resolving Conflicts...")
                await SpatialCalculationService.resolve_same_type_conflicts(db, project_id)
                await db.commit()
                
                print(f"  Done!")
            except Exception as e:
                print(f"  Error: {e}")
                await db.rollback()

asyncio.run(run_all())
