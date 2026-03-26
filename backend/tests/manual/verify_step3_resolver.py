
import asyncio
import os
import sys
from uuid import uuid4

# Add backend directory to sys.path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../")))

from src.db.session import async_session_maker
from src.services.coordinate_resolver_service import CoordinateResolverService
from src.db.models import Project, Floor, Member, Organization, User

async def verify_resolver():
    async with async_session_maker() as db:
        print("--- Starting Verification: CoordinateResolverService ---")
        
        # 1. Setup Data
        org_id = uuid4()
        # Create Org (Skipping for brevity if constraints allow, else create one)
        # Using existing Org might be better if constraints enforce it.
        # But let's assume we can create project linked to a dummy org ID for test if constraints are loose,
        # or we need to insert org first. Models say Org ID is FK.
        
        await db.execute(text("INSERT INTO organizations (id, name, slug) VALUES (:id, 'Test Org', :slug) ON CONFLICT DO NOTHING"), {"id": org_id, "slug": f"test-org-{org_id}"})
        
        proj_id = uuid4()
        project = Project(id=proj_id, name="Resolver Test Project", organization_id=org_id)
        db.add(project)
        
        floor_id = uuid4()
        floor = Floor(id=floor_id, project_id=proj_id, name="1F", elevation=0)
        db.add(floor)
        
        # Anchor Member (C1) at (100, 100) Absolute (Origin)
        anchor_id = uuid4()
        anchor = Member(
            id=anchor_id, floor_id=floor_id, type="COL", name="C1",
            pos_x=100.0, pos_y=100.0, pos_z=0.0,
            is_anchor=True, relative_x=0.0, relative_y=0.0
        )
        db.add(anchor)
        
        # Target Member (C2) - Initially absolute pos 999 (wrong), Relative to Anchor = (5000, 2000)
        # Expected Absolute: 100+5000=5100, 100+2000=2100
        target_id = uuid4()
        target = Member(
            id=target_id, floor_id=floor_id, type="COL", name="C2",
            pos_x=999.0, pos_y=999.0, pos_z=0.0,
            is_anchor=False, relative_x=5000.0, relative_y=2000.0
        )
        db.add(target)
        
        await db.commit()
        print(f"Created Project {proj_id}, Anchor C1(100,100), Target C2(999,999) with Relative(5000,2000)")
        
        # 2. Run Resolver
        print("Running resolve_coordinates...")
        count = await CoordinateResolverService.resolve_coordinates(db, proj_id)
        print(f"Resolved {count} members.")
        
        # 3. Verify
        await db.refresh(target)
        print(f"C2 New Position: ({target.pos_x}, {target.pos_y})")
        
        expected_x = 100.0 + 5000.0
        expected_y = 100.0 + 2000.0
        
        if target.pos_x == expected_x and target.pos_y == expected_y:
            print("[SUCCESS] Position updated correctly based on Anchor.")
        else:
            print(f"[FAILURE] Expected ({expected_x}, {expected_y}), got ({target.pos_x}, {target.pos_y})")

        # Cleanup
        await db.execute(text("DELETE FROM projects WHERE id = :pid"), {"pid": proj_id})
        await db.commit()

if __name__ == "__main__":
    from sqlalchemy import text
    asyncio.run(verify_resolver())
