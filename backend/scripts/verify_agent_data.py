
import asyncio
import sys
import os
import uuid
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

# Import models & services
sys.path.append(os.getcwd())
sys.path.append(os.path.join(os.getcwd(), "backend"))
from src.db.models import Project, Floor, Member, Grid
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2, CalculationMode
from src.config import settings

async def verify_agent_data():
    db_url = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(db_url)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    
    project_name = "新栄1丁目 (AI Analysis)"
    
    print(f"DB URL: {db_url}")
    
    async with async_session() as db:
        # Debug: Check table columns in this session
        try:
             cols = await db.execute(text("SELECT column_name FROM information_schema.columns WHERE table_name = 'openings'"))
             print(f"Openings columns: {[c[0] for c in cols.all()]}")
        except Exception as e:
             print(f"Failed to inspect columns: {e}")

        print(f"\n--- [Sho Theory] Verifying Agent Data: {project_name} ---")
        
        # 1. Check Project
        stmt = select(Project).where(Project.name == project_name)
        project = (await db.execute(stmt)).scalars().first()
        
        if not project:
            print("[ERROR] Project not found!")
            return
        
        print(f"[OK] Project Found: {project.id}")
        
        # 2. Check Floors and Members
        floors_stmt = select(Floor).where(Floor.project_id == project.id).order_by(Floor.elevation)
        floors = (await db.execute(floors_stmt)).scalars().all()
        
        total_members = 0
        total_cols = 0
        
        for floor in floors:
            members_stmt = select(Member).where(Member.floor_id == floor.id)
            members = (await db.execute(members_stmt)).scalars().all()
            
            floor_cols = [m for m in members if m.type == 'COL']
            floor_beams = [m for m in members if m.type == 'GIR' or m.type == 'BEAM']
            floor_walls = [m for m in members if m.type == 'WAL']
            
            print(f"  Floor: {floor.name:<5} | Cols: {len(floor_cols):<3} | Beams: {len(floor_beams):<3} | Walls: {len(floor_walls):<3}")
            
            total_members += len(members)
            total_cols += len(floor_cols)
            
            # 3. Check specific Column symbols
            c_labels = [m.name for m in floor_cols if m.name.startswith('C')]
            if c_labels:
                print(f"    Sample Columns: {c_labels[:5]} ...")
            else:
                print("    [WARN] No 'C' prefixed columns found!")

        if total_members == 0:
            print("[ERROR] No members registered!")
            return

        # 4. Run Calculation (Geometry & Area)
        print("\n[INFO] Running Geometric Calculation (Sho Theory)...")
        try:
            # A. Generate Polygons (2D from Params) - FIRST
            p_count = await SpatialCalculationServiceV2.generate_polygons_from_params(db, project.id)
            await db.commit()
            print(f"  - Polygons Generated ({p_count} rows)")
            
            # B. Generate Solids (3D from 2D) - SECOND
            s_count = await SpatialCalculationServiceV2.generate_solids(db, project.id)
            await db.commit()
            print(f"  - Solids Generated ({s_count} rows)")

            # C. Calculate Net Geometries (Interative Diff) - THIRD
            print("  - Calculating Net Geometry (Heavy)...")
            await SpatialCalculationServiceV2.calculate_net_geometries_optimized(db, project.id)
            await db.commit()
            print("  - Net Geometry Calculated")
            
            # D. Calculate Areas and Set Review Flags
            result = await SpatialCalculationServiceV2.calculate_formwork_areas(
                db, project.id, mode=CalculationMode.STANDARD
            )
            
            calculated_count = result.get("calculated", 0)
            needs_review_count = result.get("needs_review", 0)
            total_count = result.get("total", 0)
            
            # Get total area
            area_res = await db.execute(text("""
                SELECT SUM(formwork_area_sfcgal) FROM members m
                JOIN floors f ON m.floor_id = f.id
                WHERE f.project_id = :pid AND formwork_area_sfcgal > 0
            """), {"pid": str(project.id)})
            total_area = area_res.scalar() or 0.0
            
            print(f"\n[RESULT] Calculation Completed.")
            print(f"  - Calculated Members: {calculated_count}/{total_count}")
            print(f"  - Needs Review: {needs_review_count} (人間の確認が必要)")
            print(f"  - Total Formwork Area: {total_area:.2f} m2")
            
            if calculated_count > 0 and total_area > 0:
                print("\n[SUCCESS] AI Agent Simulation Verified! Geometry is valid.")
            else:
                print("\n[ERROR] Calculation produced 0 results.")

        except Exception as e:
            print(f"\n[ERROR] Calculation Failed: {e}")
            import traceback
            with open("verify_traceback.txt", "w", encoding="utf-8") as f:
                traceback.print_exc(file=f)
            traceback.print_exc()

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(verify_agent_data())
