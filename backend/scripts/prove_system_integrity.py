
import asyncio
import os
import sys
from dotenv import load_dotenv
from sqlalchemy import text, select

# Load Environment
backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "../"))
sys.path.append(backend_dir)
load_dotenv(os.path.join(backend_dir, ".env"))

from src.db.session import get_db_session
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2
from src.db.models import Project, Floor, Member

async def prove_integrity():
    print(f"--- SYSTEM INTEGRITY PROOF (PERSISTENT) ---")
    async with get_db_session() as db:
        # 1. Create Demo Project
        project = Project(name="PROOF_OF_CONCEPT", description="User Verification Artifact")
        db.add(project)
        await db.flush()
        
        floor = Floor(project=project, name="1F", elevation=0.0)
        db.add(floor)
        await db.flush()
        
        # 2. Create a 1m x 1m x 1m Cube (Column)
        # Expected Formwork Area: 1m * 4 sides * 1m height = 4.0 m2
        member = Member(
            floor_id=floor.id,
            name="DEMO_CUBE",
            type="COL",
            width=1000, height=1000, depth=1000,
            pos_x=0, pos_y=0, pos_z=0
        )
        db.add(member)
        await db.commit()
        
        print(f"[CREATED] Project: {project.id}")
        print(f"[CREATED] Member:  {member.id} (1m Cube)")
        
        # 3. Run Calculation
        print("[CALCULATING] Running Spatial Engine...")
        await SpatialCalculationServiceV2.run_full_pipeline(db, project.id)
        await db.commit() # PERSIST!
        
        # 4. Verify
        await db.refresh(member)
        area = member.formwork_area_sfcgal
        
        print(f"\n[RESULT]")
        print(f"  EXPECTED Area: 4,000,000 mm2 (4.0 m2)")
        print(f"  ACTUAL Area:   {area:,.0f} mm2")
        
        # Allow 0.1% tolerance for floating point math
        if abs(area - 4000000.0) < 1.0:
            print("\n>> VERIFICATION: SUCCESS (Logic Matches Physics)")
            print("\n[HOW TO VERIFY MANUALLY]")
            print(f"Run this command to see the data:")
            print(f"docker exec formwork-db psql -U postgres -d formwork -c \"SELECT name, formwork_area_sfcgal FROM members WHERE name='DEMO_CUBE';\"")
        else:
            print(f"\n>> VERIFICATION: FAILED (Got {area})")

if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(prove_integrity())
