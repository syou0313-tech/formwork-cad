
import asyncio
import os
import sys
from uuid import uuid4
from sqlalchemy import text

# Add backend directory to sys.path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../")))

from src.db.session import async_session_maker
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2
from src.db.models import Project, Floor, Member

async def verify_e2e():
    async with async_session_maker() as db:
        print("--- Starting E2E Verification: Anchor-Based Workflow ---")
        
        # 1. Setup Data
        org_id = uuid4()
        await db.execute(text("INSERT INTO organizations (id, name, slug) VALUES (:id, 'E2E Org', :slug) ON CONFLICT DO NOTHING"), {"id": org_id, "slug": f"e2e-org-{org_id}"})
        
        proj_id = uuid4()
        project = Project(id=proj_id, name="E2E Anchor Test", organization_id=org_id)
        db.add(project)
        
        floor_id = uuid4()
        floor = Floor(id=floor_id, project_id=proj_id, name="1F", elevation=0)
        db.add(floor)
        
        # C1 (Anchor)
        c1_id = uuid4()
        c1 = Member(
            id=c1_id, floor_id=floor_id, type="COL", name="C1",
            width=0.6, depth=0.6, height=3.5,
            pos_x=0.0, pos_y=0.0, pos_z=0.0,
            is_anchor=True, relative_x=0.0, relative_y=0.0
        )
        db.add(c1)
        
        # C2 (Target)
        c2_id = uuid4()
        c2 = Member(
            id=c2_id, floor_id=floor_id, type="COL", name="C2",
            width=0.6, depth=0.6, height=3.5,
            pos_x=999.0, pos_y=999.0, pos_z=0.0, # Wrong
            is_anchor=False, relative_x=6.0, relative_y=0.0
        )
        db.add(c2)
        
        # G1 (Beam)
        g1_id = uuid4()
        g1 = Member(
            id=g1_id, floor_id=floor_id, type="GIR", name="G1",
            width=6.0, depth=0.4, height=0.6, 
            pos_x=999.0, pos_y=999.0, pos_z=3.2,
            is_anchor=False, relative_x=3.0, relative_y=0.0 
        )
        db.add(g1)
        
        await db.commit()
        print(f"Created Members: C1(Anchor), C2, G1")

        # 2. Run Integrated Pipeline
        print("Running full pipeline (Resolver -> Spatial -> Formwork)...")
        results = await SpatialCalculationServiceV2.run_full_pipeline(db, proj_id)
        print(f"Pipeline Result: {results}")

        # 3. Validation
        await db.refresh(c2)
        await db.refresh(g1)
        
        # 3.1 Verify Coordinates
        print(f"C2 Pos: ({c2.pos_x}, {c2.pos_y})")
        if c2.pos_x == 6.0 and c2.pos_y == 0.0:
            print("[OK] C2 Coordinates Resolved")
        else:
            print(f"[FAIL] C2 Coordinates Mismatch. Expected (6.0, 0.0)")

        print(f"G1 Pos: ({g1.pos_x}, {g1.pos_y})")
        if g1.pos_x == 3.0 and g1.pos_y == 0.0:
             print("[OK] G1 Coordinates Resolved")
        else:
             print(f"[FAIL] G1 Coordinates Mismatch. Expected (3.0, 0.0)")

        # 3.2 Verify Formwork Area
        await db.refresh(c1)
        print(f"C1 Formwork: {c1.formwork_area_sfcgal}")
        print(f"C2 Formwork: {c2.formwork_area_sfcgal}")
        print(f"G1 Formwork: {g1.formwork_area_sfcgal}")

        if c1.formwork_area_sfcgal is not None and c1.formwork_area_sfcgal > 0:
            print("[OK] C1 Formwork Calculated")
        else:
             print("[FAIL] C1 Formwork Missing")
             
        if g1.formwork_area_sfcgal is not None:
             print("[OK] G1 Formwork Calculated")

        # Cleanup
        await db.execute(text("DELETE FROM projects WHERE id = :pid"), {"pid": proj_id})
        await db.commit()
        print("Cleanup done.")

if __name__ == "__main__":
    asyncio.run(verify_e2e())
