import asyncio
import uuid
import sys
import os

# Add backend directory to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.db.session import async_session_maker
from src.db.models import Project, Floor, Member, Grid, User, Organization
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2
from sqlalchemy import select, delete

async def verify_nudge():
    async with async_session_maker() as db:
        print("=== Starting Nudge Verification ===")
        
        # 1. Setup Test Data
        org_id = uuid.uuid4()
        user_id = uuid.uuid4()
        project_id = uuid.uuid4()
        floor_id = uuid.uuid4()
        
        # Create Dummy User/Org/Project/Floor (Use raw SQL or models if session allows)
        # Note: We depend on existing DB constraints, so we might need proper setup.
        # But simpler to just query an existing admin user/org to attach to?
        # Let's try to create a fresh isolated test case with transient data if possible,
        # but FKs require existence.
        # Faster: Use the admin user we created earlier.
        
        admin_user = (await db.execute(select(User).where(User.email == "admin@example.com"))).scalar_one_or_none()
        if not admin_user:
            print("Error: Admin user not found. Run create_admin.py first.")
            return

        # Create Test Project
        project = Project(
            id=project_id,
            name="Nudge Verification Project",
            organization_id=admin_user.organization_id,
            created_by=admin_user.id
        )
        db.add(project)
        
        floor = Floor(id=floor_id, project_id=project_id, name="1F", elevation=0.0)
        db.add(floor)
        
        # Create Grids
        # Grid X1 at 0.0
        grid_x = Grid(floor_id=floor_id, axis_type="X", label="X1", coordinate=0.0)
        # Grid Y1 at 0.0
        grid_y = Grid(floor_id=floor_id, axis_type="Y", label="Y1", coordinate=0.0)
        db.add(grid_x)
        db.add(grid_y)
        
        # Create Members with various offsets
        members = [
            # Case 1: Exact match (0.0) -> Should stay 0.0
            Member(floor_id=floor_id, type="COL", name="Exact", pos_x=0.0, pos_y=0.0, pos_z=0, width=0.5, height=3.0, depth=0.5),
            
            # Case 2: +5mm offset (0.005) -> Should snap to 0.0
            Member(floor_id=floor_id, type="COL", name="Plus5mm", pos_x=0.005, pos_y=0.0, pos_z=0, width=0.5, height=3.0, depth=0.5),
            
            # Case 3: -9mm offset (-0.009) -> Should snap to 0.0
            Member(floor_id=floor_id, type="COL", name="Minus9mm", pos_x=-0.009, pos_y=0.0, pos_z=0, width=0.5, height=3.0, depth=0.5),
            
            # Case 4: +15mm offset (0.015) -> Should NOT snap
            Member(floor_id=floor_id, type="COL", name="Plus15mm", pos_x=0.015, pos_y=0.0, pos_z=0, width=0.5, height=3.0, depth=0.5),
        ]
        
        for m in members:
            db.add(m)
            
        await db.commit()
        print("Data setup complete.")
        
        # 2. Run Nudge
        print("\nRunning apply_nudge...")
        count = await SpatialCalculationServiceV2.apply_nudge(db, project_id)
        print(f"Snapped count: {count} (Expected 2 or 3 depending on implementation, here we expect Plus5mm and Minus9mm to move X. Exact is already there.)")
        
        # Force refresh to see raw SQL updates
        db.expire_all()
        
        # 3. Verify Results
        # Reload members
        results = (await db.execute(select(Member).where(Member.floor_id == floor_id))).scalars().all()
        
        passed = True
        for m in results:
            print(f"Member '{m.name}': pos_x={m.pos_x}, is_snapped={m.is_snapped}")
            if m.name == "Exact" and m.pos_x != 0.0:
                print("  [FAIL] Exact moved!")
                passed = False
            elif m.name == "Plus5mm":
                if abs(m.pos_x) < 0.0001 and m.is_snapped:
                    print("  [PASS] Plus5mm snapped to 0.0")
                else:
                    print(f"  [FAIL] Plus5mm did NOT snap properly (pos={m.pos_x}, snapped={m.is_snapped})")
                    passed = False
            elif m.name == "Minus9mm":
                if abs(m.pos_x) < 0.0001 and m.is_snapped:
                    print("  [PASS] Minus9mm snapped to 0.0")
                else:
                    print(f"  [FAIL] Minus9mm did NOT snap properly (pos={m.pos_x}, snapped={m.is_snapped})")
                    passed = False
            elif m.name == "Plus15mm":
                if abs(m.pos_x - 0.015) < 0.0001 and not m.is_snapped:
                    print("  [PASS] Plus15mm stayed at 0.015")
                else:
                    print(f"  [FAIL] Plus15mm moved unexpectedly or marked snapped (pos={m.pos_x}, snapped={m.is_snapped})")
                    passed = False
                    
        # 4. Cleanup
        print("\nCleaning up...")
        await db.delete(project) # Cascades
        await db.commit()
        
        if passed:
            print("\n=== VERIFICATION SUCCESS ===")
        else:
            print("\n=== VERIFICATION FAILED ===")

if __name__ == "__main__":
    asyncio.run(verify_nudge())
