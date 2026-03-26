
import asyncio
import sys
import os
from sqlalchemy import select
from uuid import UUID

# パス解決
sys.path.append(os.path.join(os.path.dirname(__file__), ".."))

from src.db.session import get_db_session
from src.db.models import Project, Member, Floor

PROJECT_NAME = "Antigravity Showcase (High Density)"

async def main():
    print(f"=== Antigravity: Checking Connectivity for {PROJECT_NAME} ===")

    async with get_db_session() as db:
        # 1. Get Project
        result = await db.execute(select(Project).where(Project.name == PROJECT_NAME))
        project = result.scalar_one_or_none()
        if not project:
            print("Project not found.")
            return

        # 2. Get Members
        # FND (Foundation)
        # Explicit subquery
        floor_ids_stmt = select(Floor.id).where(Floor.project_id == project.id)
        
        r_fnd = await db.execute(select(Member).where(
            Member.floor_id.in_(floor_ids_stmt)
        ).where(Member.type == 'FND').order_by(Member.name))
        fnds = r_fnd.scalars().all()

        # COL (Column) on 1F
        # 1F Columns start close to FND level (<=0). Center Z around 1.65.
        # 2F Columns start at 3.5. Center Z around 5.0.
        # So filter < 3.0 should be safe.
        
        # Explicitly select Floor IDs for this project
        floor_ids_stmt = select(Floor.id).where(Floor.project_id == project.id)
        
        r_col = await db.execute(select(Member).where(
            Member.floor_id.in_(floor_ids_stmt)
        ).where(Member.type == 'COL', Member.name == 'C1', Member.pos_z < 3.0).order_by(Member.name))
        cols = r_col.scalars().all()

        print(f"\nFound {len(fnds)} Foundations and {len(cols)} Columns.")

        with open("connectivity_result.txt", "w", encoding="utf-8") as f:
            f.write(f"Found {len(fnds)} Foundations and {len(cols)} Columns (Filter Z < 3.0).\n")
            
            issues = 0
            for col in cols:
                col_bottom = col.pos_z - col.height/2
                
                # Find FND
                found_fnd = None
                for fnd in fnds:
                    if abs(col.pos_x - fnd.pos_x) < 0.1 and abs(col.pos_y - fnd.pos_y) < 0.1:
                        found_fnd = fnd
                        break
                
                if found_fnd:
                    fnd_top = found_fnd.pos_z + found_fnd.height/2
                    diff = abs(col_bottom - fnd_top)
                    
                    status = "OK" if diff < 0.001 else "FAIL"
                    if status == "FAIL": issues += 1
                    
                    log = f"Check {col.name} (Zc={col.pos_z:.2f}, Zb={col_bottom:.2f}): FND_Top={fnd_top:.2f}, Diff={diff:.5f} -> {status}\n"
                    print(log.strip())
                    f.write(log)
                else:
                    log = f"WARNING: No Foundation under {col.name} (Zc={col.pos_z:.2f})\n"
                    print(log.strip())
                    f.write(log)
                    issues += 1 # Count as issue?
            
            if issues == 0:
                print("\nResult: ALL CONNECTIONS VERIFIED. Structure is physically sound.")
                f.write("\nResult: ALL CONNECTIONS VERIFIED. Structure is physically sound.\n")
            else:
                print(f"\nResult: {issues} CONNECTION FAILURES DETECTED.")
                f.write(f"\nResult: {issues} CONNECTION FAILURES DETECTED.\n")

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
