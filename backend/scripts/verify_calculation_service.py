
import asyncio
import os
import sys
from uuid import uuid4

# Add backend directory to sys.path
sys.path.append(os.path.join(os.path.dirname(__file__), '..'))


# Force DB URL for local verification script (Docker Port 5434)
os.environ["DATABASE_URL"] = "postgresql://postgres:postgres@localhost:5434/formwork"

from src.db.session import async_session_maker
from src.services.calculation_service import CalculationService
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2
from src.db.models import Project, Floor, Member, Grid
from sqlalchemy import text

async def main():
    print("--- Verifying CalculationService Logic ---")
    async with async_session_maker() as db:
        # 1. Setup Data (Project, Floor, Grid, Member)
        project_id = uuid4()
        floor_id = uuid4()
        grid_x_id = uuid4()
        member_id = uuid4()
        
        print(f"Creating Test Data... (Project: {project_id})")

        # Note: We use raw SQL or models. For robustness, models are better but might need valid FKs if DB strictly enforces them (it does).
        # We need to insert a Project and Floor to satisfy FKs.
        
        # Cleanup first (optional, but good for local dev)
        # await db.execute(text("DELETE FROM projects WHERE id = :id"), {"id": project_id})
        
        try:
            # Cleanup first (optional, but good for local dev)
            # await db.execute(text("DELETE FROM projects WHERE id = :id"), {"id": project_id})
 
            # Wait, Organization FK usually exists. Let's check permissions/deps. 
            # Actually, `projects` table often has org_id. If strict FK, we might fail. 
            # Let's assume we can insert minimal data or use existing.
            # Ideally, we should fetch an existing project.
            
            # Strategy: Fetch existing project or try to create one.
            # If Org ID is FK, we need an Org. 
            # Let's use raw SQL to verify environment first.
            result = await db.execute(text("SELECT id FROM organizations LIMIT 1"))
            org_id = result.scalar()
            if not org_id:
                print("No Organization found. Creating dummy organization.")
                org_id = uuid4()
                await db.execute(text("INSERT INTO organizations (id, name, slug) VALUES (:id, 'Test Org', 'test-org')"), {"id": org_id})
            
            db.add(Project(id=project_id, name="CalcTest Project", organization_id=org_id))
            print(f"Session New (After Project): {db.new}")
            await db.flush() # Force insert Project
            
            db.add(Floor(id=floor_id, project_id=project_id, name="1F", elevation=0.0))
            db.add(Grid(id=grid_x_id, floor_id=floor_id, axis_type='X', label='X1', coordinate=0.0))
            
            # Member (Parametric)
            # Width=0.5, Depth=0.5, Height=3.0 -> Volume should be 0.75
            # We set these dimensions. DB Trigger `sync_member_geometry` should run.
            # Then `calculate_concrete_volume` trigger should run.
            member = Member(
                id=member_id,
                floor_id=floor_id,
                type='COL',
                name='C1',
                width=0.5,
                depth=0.5,
                height=3.0,
                grid_id_x=grid_x_id,
                offset_x=0.0,
                offset_y=0.0,
                pos_z=0.0,
                is_confirmed=True
            )
            db.add(member)
            await db.commit()
            
            print("Data committed. Triggering DB calculations...")
            
            # 2. Refresh to check DB triggers
            await db.refresh(member)
            print(f"Trigger Check - Geometry: {'OK' if member.geometry else 'MISSING'}")
            print(f"Trigger Check - Concrete Volume: {member.concrete_volume}")
            
            if member.concrete_volume is None:
                print("!! FAILURE: Concrete Volume is None. Trigger did not fire or failed.")
            else:
                 # Check value (approx 0.75)
                 if abs(member.concrete_volume - 0.75) < 0.001:
                     print(f"SUCCESS: DB Volume matches expected (0.75).")
                 else:
                     print(f"WARNING: DB Volume {member.concrete_volume} != 0.75. (This might be correct if logic allows simple multipication, but confirms DB value is present)")

            # 3. Test CalculationService
            print("\nCalling CalculationService.calculate_project_formwork...")
            result = await CalculationService.calculate_project_formwork(db, project_id, save_history=False)
            
            # Verify Result
            print("Result Summary:", result['total_concrete_volume'])
            
            details = result['details']
            if not details:
                print("!! FAILURE: No details returned.")
            else:
                target_detail = next((d for d in details if d['id'] == str(member_id)), None)
                if target_detail:
                    vol = target_detail['concrete_volume']
                    print(f"Service Return Value: {vol}")
                    if vol == member.concrete_volume: # JIS Rounding might affect check, but raw values should overlap or be very close
                        print("SUCCESS: Service is returning DB-derived volume.")
                    else:
                        # CalculationService applies JIS rounding (3 decimal places)
                        # DB might be higher precision.
                        from src.services.spatial_calculation_service_v2 import jis_round
                        if jis_round(member.concrete_volume, 3) == vol:
                             print("SUCCESS: Service returning JIS-rounded DB volume.")
                        else:
                             print(f"!! FAILURE: Service value {vol} mismatch with DB {member.concrete_volume}")
                else:
                    print("!! FAILURE: Test member not found in results.")


            # 4. Test Parametric Update (Grid Move)
            print("\n--- Testing Grid Move Propagation ---")
            print(f"Original Member Pos X: {member.pos_x} (Should be 0.0)")
            
            # Move Grid X1 from 0.0 to 10.0
            print("Updating Grid X coordinate to 10.0...")
            await db.execute(text("UPDATE grids SET coordinate = 10.0 WHERE id = :id"), {"id": grid_x_id})
            await db.commit()
            
            # Check Member Position
            await db.refresh(member)
            print(f"New Member Pos X: {member.pos_x}")
            
            if abs(member.pos_x - 10.0) < 0.001:
                print("SUCCESS: Member moved with Grid!")
            else:
                print(f"!! FAILURE: Member did not move. Expected 10.0, got {member.pos_x}")

        except Exception as e:
            print(f"ERROR: {e}")
            import traceback
            traceback.print_exc()
        finally:
            # Cleanup
            print("\nCleaning up...")
            # Delete children first to avoid FK violation if ON DELETE CASCADE is missing in DB
            await db.execute(text("DELETE FROM members WHERE floor_id IN (SELECT id FROM floors WHERE project_id = :id)"), {"id": project_id})
            await db.execute(text("DELETE FROM grids WHERE floor_id IN (SELECT id FROM floors WHERE project_id = :id)"), {"id": project_id})
            await db.execute(text("DELETE FROM floors WHERE project_id = :id"), {"id": project_id})
            await db.execute(text("DELETE FROM projects WHERE id = :id"), {"id": project_id})
            await db.commit()

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
