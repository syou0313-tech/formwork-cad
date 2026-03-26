
import asyncio
import sys
import os
from uuid import uuid4

# Add backend directory to sys.path
sys.path.append(os.path.join(os.getcwd(), 'backend'))

from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy import text

# Hardcode DB URL to avoid config import issues if environment not set
DATABASE_URL = "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/formwork"

from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2
from src.db.models import Project, Floor, Member

async def verify():
    engine = create_async_engine(DATABASE_URL)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    
    project_id = uuid4()
    floor_id = uuid4()
    
    async with async_session() as db:
        print(f"Creating Test Project {project_id}")
        
        # 1. Setup Data
        project = Project(id=project_id, name="Integrity Test Project")
        floor = Floor(id=floor_id, project_id=project_id, name="1F", elevation=0.0)
        db.add(project)
        db.add(floor)
        
        # 2. Create Isolated Beam (Floating)
        beam = Member(
            id=uuid4(), floor_id=floor_id, type='GIR', name='G1',
            pos_x=0.0, pos_y=0.0, pos_z=3.0,
            width=0.5, depth=0.5, height=5.0, # height is length for GIR? No, height is Y dimension usually?
            # Wait, Member model: width(X size), depth(Y size), height(Z size) ??
            # Usually for Beam: width=width, depth=height(cross section), length?
            # Geometry generation depends on how we define it.
            # Assuming standard box generation.
            # Let's verify 'apply_nudge' logic or just update 'solid_geometry' directly?
            # SpatialCalculationServiceV2 uses solid_geometry. 
            # I must ensure solid_geometry is populated.
            # Usually 'calculate_quantities' populates it.
            # Or I can manually insert it using ST_MakeSolid(ST_MakeBox3D(...))
        )
        # But wait, validation relies on solid_geometry.
        # If I don't run calculation, solid_geometry is NULL.
        # So I need to set solid_geometry manually for test.
        db.add(beam)
        await db.flush()
        
        # Update geometry
        # Beam at (0,0,3) to (5,0,3) (Length 5 along X)
        # Box from (0, -0.25, 3) to (5, 0.25, 3.5)
        # ST_MakeEnvelope(minx, miny, maxx, maxy, srid) is 2D.
        # ST_3DMakeBox(ST_MakePoint(0, -0.25, 3), ST_MakePoint(5, 0.25, 3.5))
        
        await db.execute(text(f"""
            UPDATE members 
            SET solid_geometry = ST_SetSRID(ST_3DMakeBox(
                ST_MakePoint(0, -0.25, 3), 
                ST_MakePoint(5, 0.25, 3.5)
            ), 3857)
            WHERE id = '{beam.id}'
        """))
        await db.commit()
        
        # 3. Validate Isolated
        print("Running Validation (Isolated)...")
        res = await SpatialCalculationServiceV2.validate_structural_integrity(db, project_id)
        print(f"Result: {res}")
        
        await db.refresh(beam)
        print(f"Beam Status: {beam.integrity_status}, Message: {beam.integrity_message}")
        if beam.integrity_status != 'INVALID':
            print("❌ FAILED: Beam should be INVALID")
        else:
            print("✅ PASS: Beam is INVALID")
            
        # 4. Add Supports (2 Columns)
        # Col1 at (0, 0, 0)
        col1 = Member(
            id=uuid4(), floor_id=floor_id, type='COL', name='C1',
            pos_x=0.0, pos_y=0.0, pos_z=0.0
        )
        # Col2 at (5, 0, 0)
        col2 = Member(
            id=uuid4(), floor_id=floor_id, type='COL', name='C2',
            pos_x=5.0, pos_y=0.0, pos_z=0.0
        )
        db.add(col1)
        db.add(col2)
        await db.flush()
        
        # Update Col Geometry
        # Col1: Box( -0.25, -0.25, 0, 0.25, 0.25, 3.0 ) -> Intersects Beam at Z=3
        await db.execute(text(f"""
            UPDATE members 
            SET solid_geometry = ST_SetSRID(ST_3DMakeBox(
                ST_MakePoint(-0.25, -0.25, 0), 
                ST_MakePoint(0.25, 0.25, 3.0)
            ), 3857)
            WHERE id = '{col1.id}'
        """))
        
        # Col2: Box( 4.75, -0.25, 0, 5.25, 0.25, 3.0 )
        await db.execute(text(f"""
            UPDATE members 
            SET solid_geometry = ST_SetSRID(ST_3DMakeBox(
                ST_MakePoint(4.75, -0.25, 0), 
                ST_MakePoint(5.25, 0.25, 3.0)
            ), 3857)
            WHERE id = '{col2.id}'
        """))
        await db.commit()
        
        # 5. Validate Supported
        print("Running Validation (Supported)...")
        res = await SpatialCalculationServiceV2.validate_structural_integrity(db, project_id)
        print(f"Result: {res}")
        
        await db.refresh(beam)
        print(f"Beam Status: {beam.integrity_status}, Message: {beam.integrity_message}")
        if beam.integrity_status != 'VALID':
            print("❌ FAILED: Beam should be VALID")
        else:
            print("✅ PASS: Beam is VALID")
            
        # Cleanup
        # await db.execute(text(f"DELETE FROM projects WHERE id = '{project_id}'"))
        # await db.commit()

if __name__ == "__main__":
    try:
        asyncio.run(verify())
    except Exception:
        import traceback
        traceback.print_exc()
