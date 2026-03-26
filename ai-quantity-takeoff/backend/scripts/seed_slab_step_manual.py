
import asyncio
import sys
import os
from uuid import UUID
from shapely.geometry import box
from geoalchemy2.shape import from_shape
from sqlalchemy import select

# Ensure backend directory is in path
sys.path.append(os.getcwd())

from app.db.session import SessionLocal, engine
from app.models.spatial import SpatialSlab, SpatialSlabStep, Base

async def seed_data():
    print("🚀 Starting Slab Step Seeding...")
    
    # 1. Ensure Table Exists
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    print("✅ Tables ensured.")

    async with SessionLocal() as session:
        # 1. Get a parent slab (assuming one exists)
        project_id = UUID("00000000-0000-0000-0000-000000000001")
        result = await session.execute(
            select(SpatialSlab).where(SpatialSlab.project_id == project_id).limit(1)
        )
        parent_slab = result.scalars().first()
        
        if not parent_slab:
            print("❌ No parent slab found. Please seed spatial data first.")
            return

        print(f"✅ Found parent slab ID: {parent_slab.id}")

        # Check for existing mock
        existing = await session.execute(
            select(SpatialSlabStep).where(SpatialSlabStep.parent_slab_id == parent_slab.id)
        )
        if existing.scalars().first():
            print("⚠️ Mock step already exists. Skipping.")
            return

        # 2. Create Mock Slab Step
        step_geom = box(1000, 1000, 2600, 2600)
        step_wkb = from_shape(step_geom, srid=4326)
        
        step = SpatialSlabStep(
            project_id=project_id,
            parent_slab_id=parent_slab.id,
            geometry=step_wkb,
            step_type="depression",
            vertical_offset_mm=-200.0,
            perimeter_length_mm=6400.0,
            contact_length_mm=0.0,
            effective_perimeter_length_mm=6400.0,
            side_formwork_area_sqm=1.28,
            description="[MOCK] UB Depression"
        )
        
        session.add(step)
        await session.commit()
        print(f"✅ Seeded mock SlabStep: {step.description}")

if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(seed_data())
