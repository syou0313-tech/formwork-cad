
import asyncio
import sys
import os
sys.path.append(os.getcwd())

from src.db.session import async_session_maker
from src.db.models import Project, Member, Floor
from sqlalchemy import select, text

async def verify_rules():
    async with async_session_maker() as db:
        proj = (await db.execute(select(Project).where(Project.name.like('%新栄1丁目%')))).scalars().first()
        if not proj:
            print("Project not found")
            return

        print(f"=== Precision Verification: Sho Protocol Rule 9.1 & 9.2 for {proj.name} ===")
        
        # Test Case 1: Column Perimeter check
        # Rule: Formwork = (Width + Depth) * 2 * Height (Side faces)
        # Note: Top and Bottom faces are excluded.
        res_col = await db.execute(select(Member).where(Member.type == 'COL', Member.floor_id != None).limit(3))
        cols = res_col.scalars().all()
        
        for m in cols:
            theoretical_side_area = (m.width + m.depth) * 2 * m.height / 1e6 # mm2 to m2
            print(f"\nMember: {m.name} ({m.type})")
            print(f"  Dimensions: {m.width}x{m.depth}x{m.height} mm")
            print(f"  Theoretical Max Area (Perimeter): {theoretical_side_area:.4f} m2")
            print(f"  Calculated Area (SFCGAL):         {m.formwork_area_sfcgal:.4f} m2")
            
            diff = theoretical_side_area - m.formwork_area_sfcgal
            if abs(diff) < 0.0001:
                print("  [PASS] No subtractions (Independent Column)")
            else:
                print(f"  [INFO] Subtracted Area: {diff:.4f} m2")
                if diff <= 1.0:
                    # In Rule 9.1, connection <= 1.0m2 should NOT be deducted in STANDARD mode.
                    # Wait, if Calculated Area < Theoretical, it means something WAS deducted.
                    # If diff > 0 and diff <= 1.0, it might violate the "no deduction for small connections" rule.
                    print("  [WARN] Rule 9.1 Check: Small connection (<=1.0m2) seems to have been deducted?")
                else:
                    print(f"  [OK] Large connection (>1.0m2) deducted correctly.")

if __name__ == "__main__":
    asyncio.run(verify_rules())
