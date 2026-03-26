
import asyncio
import sys
import os
from uuid import UUID
from shapely.geometry import box
from geoalchemy2.shape import from_shape

# Add backend directory to sys.path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.db.session import SessionLocal
from app.models.spatial import SpatialSlab, SpatialSlabStep

async def seed_mock_step():
    project_id = UUID("00000000-0000-0000-0000-000000000001")
    
    async with SessionLocal() as session:
        # 1. Get a parent slab (assuming one exists from previous seed)
        # Assuming we have a slab on 2F
        result = await session.execute(
            "SELECT id FROM spatial_slabs WHERE project_id = :pid LIMIT 1", 
            {"pid": project_id}
        )
        row = result.first()
        if not row:
            print("No slab found. Please seed master/spatial data first.")
            return

        parent_slab_id = row[0]
        print(f"Found parent slab ID: {parent_slab_id}")

        # 2. Create a Mock Slab Step (Depression for Unit Bath)
        # Mock Geometry: 1600x1600 box (standard UB size)
        # Coordinates: Let's assume slab is around (0,0). We put this at (1000, 1000).
        step_geom = box(1000, 1000, 2600, 2600)
        step_wkb = from_shape(step_geom, srid=4326)
        
        # Calculation Mock
        # Perimeter = 1600*4 = 6400mm
        # Contact = 0 (Internal)
        # Effective = 6400
        # Depth = 200mm
        # Area = 6400 * 200 / 1e6 = 1.28 m2
        
        step = SpatialSlabStep(
            project_id=project_id,
            parent_slab_id=parent_slab_id,
            geometry=step_wkb,
            step_type="depression",
            vertical_offset_mm=-200.0,
            perimeter_length_mm=6400.0,
            contact_length_mm=0.0,
            effective_perimeter_length_mm=6400.0,
            side_formwork_area_sqm=1.28,
            description="Mock UB Depression Check"
        )
        
        session.add(step)
        await session.commit()
        print(f"Seeded mock SlabStep: {step.description} (Area: {step.side_formwork_area_sqm} m2)")

if __name__ == "__main__":
    # Since SQLAlchemy async requires running in loop
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
        
    asyncio.run(seed_mock_step())
