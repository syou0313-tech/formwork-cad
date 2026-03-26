
import asyncio
import sys
import os
import logging
from uuid import uuid4
from sqlalchemy import text, select

# Add backend directory to sys.path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "../")))

from src.db.session import get_db_session
from src.services.import_pipeline_service import ImportPipelineService
from src.db.models import Project, Floor, Member

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

async def verify_pipeline():
    print("--- Starting Phase 6 Verification: Import Pipeline ---")
    
    async with get_db_session() as db:
        # 1. Setup Data (Project & Floor)
        project_id = uuid4()
        floor_id = uuid4()
        
        # We need to insert Project and Floor to satisfy FK constraints if any, 
        # but Member model usually enforces Floor FK.
        # Let's insert dummy project and floor.
        
        # Check if Organization exists (required for Project in some schemas)
        # Using simplified insertion for verification script
        
        try:
            # Create Project
            db.add(Project(id=project_id, name="Phase6 Test Project", organization_id=None))
            
            # Create Floor
            db.add(Floor(id=floor_id, project_id=project_id, name="1F", elevation=0.0))
            
            await db.commit()
            print(f"Created Test Project: {project_id}")
            print(f"Created Test Floor: {floor_id}")
            
        except Exception as e:
            print(f"Setup Failed: {e}")
            await db.rollback()
            return

        # 2. Run Pipeline (Mock Mode)
        print("\n[Test] Running Import Pipeline (Mock Mode)...")
        
        # Dummy image data
        image_data = b"dummy_pdf_bytes"
        
        result = await ImportPipelineService.run_import_pipeline(
            db=db,
            project_id=project_id,
            image_data=image_data,
            floor_id=floor_id,
            use_mock=True
        )
        
        if result["status"] == "SUCCESS":
            print("SUCCESS: Pipeline executed successfully.")
            print(f"Extracted Members: {result['extracted_count']}")
            print(f"Calculation Result: {result['calculation_result']}")
            
            # 3. Verify DB Content
            print("\n[Verification] Checking Database Content...")
            
            stmt = select(Member).where(Member.floor_id == floor_id).order_by(Member.name)
            members = (await db.execute(stmt)).scalars().all()
            
            for m in members:
                print(f"  - {m.name} ({m.type}): Anchor={m.is_anchor}, Rel=({m.relative_x}, {m.relative_y}) -> Abs=({m.pos_x}, {m.pos_y})")
                
                # Check if coordinates are resolved
                if not m.is_anchor and m.pos_x == 0.0 and m.pos_y == 0.0 and (m.relative_x != 0 or m.relative_y != 0):
                     print(f"    WARNING: Absolute coordinates might not be resolved for {m.name}!")
                
                # Check if formwork area is calculated
                if m.formwork_area is not None:
                     print(f"    Formwork Area: {m.formwork_area} m2")
                else:
                     print(f"    WARNING: Formwork Area is NULL for {m.name}")

        else:
            print(f"FAILURE: Pipeline failed with error: {result.get('error')}")
            
        # Cleanup
        try:
            # Delete in order (Members -> Floors -> Project) or rely on Cascade if configured in DB
            # explicitly deleting helps if DB cascade is missing
            await db.execute(text("DELETE FROM members WHERE floor_id = :fid"), {"fid": floor_id})
            await db.execute(text("DELETE FROM floors WHERE id = :pid"), {"pid": floor_id}) # floor_id is id
            await db.execute(text("DELETE FROM projects WHERE id = :pid"), {"pid": project_id})
            await db.commit()
            print("\nCleanup completed.")
        except Exception as e:
            print(f"Cleanup Failed: {e}")

    print("--- Phase 6 Pipeline Verification Complete ---")

if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(verify_pipeline())
