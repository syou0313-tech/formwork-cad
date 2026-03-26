import asyncio
import uuid
import sys
import os

# Add parent directory to path to import app
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.db.database import async_session_maker
from app.models.spatial import SpatialColumn, SpatialBeam, SpatialWall
from app.models.application import Project
from sqlalchemy.future import select

from geoalchemy2.elements import WKTElement

async def seed_data():
    async with async_session_maker() as session:
        print("🌱 Seeding data...")
        
        # 1. Create or Get Project
        project_id = "00000000-0000-0000-0000-000000000001"
        result = await session.execute(select(Project).where(Project.id == project_id))
        project = result.scalars().first()
        
        if not project:
            print("Creating Test Project...")
            project = Project(id=project_id, name="Graph Test Project")
            session.add(project)
            await session.commit()
            
        print(f"Project ID: {project_id}")

        # 3. Add Columns (3x2 Grid)
        columns = []
        for x in [0, 5, 10]:
            for z in [0, 5]:
                 # Geometry: Simple box centered at x,z with 0.6 width (in meters, assuming coord system is generic)
                 # Note: Using SRID 4326 with standard cartesian coords is technically wrong but we follow existing pattern if any.
                 # Assuming coords are meters.
                 half_w = 0.3
                 wkt = f"POLYGON(({x-half_w} {z-half_w}, {x+half_w} {z-half_w}, {x+half_w} {z+half_w}, {x-half_w} {z+half_w}, {x-half_w} {z-half_w}))"
                 
                 col = SpatialColumn(
                     project_id=project_id,
                     floor="2F",
                     layer="L2_CONFIRMED",
                     width_mm=600.0,
                     depth_mm=600.0,
                     height_mm=3500.0,
                     geometry=WKTElement(wkt, srid=4326),
                     confidence=1.0,
                     member_name=f"C-{x}-{z}"
                 )
                 session.add(col)
                 columns.append(col)
        
        print(f"Added {len(columns)} columns")
        
        await session.commit()
        print("✅ Seeding complete!")

if __name__ == "__main__":
    if os.name == 'nt':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(seed_data())

