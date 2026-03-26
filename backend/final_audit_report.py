
import asyncio
import sys
import os
sys.path.append(os.getcwd())

from src.db.session import async_session_maker
from src.db.models import Project, Member, Floor
from sqlalchemy import select, text

async def final_audit():
    async with async_session_maker() as db:
        proj = (await db.execute(select(Project).where(Project.name.like('%新栄1丁目%')))).scalars().first()
        if not proj:
            print("Project not found")
            return

        print(f"=== Final Audit Report: {proj.name} ===")
        
        # 1. Successful Calculations
        res_calc = await db.execute(select(Member).where(Member.floor_id.in_(select(Floor.id).where(Floor.project_id == proj.id)), Member.formwork_area_sfcgal > 0))
        calc_count = len(res_calc.scalars().all())
        
        # 2. Needs Review (The '17' members)
        res_review = await db.execute(select(Member).where(Member.floor_id.in_(select(Floor.id).where(Floor.project_id == proj.id)), Member.needs_review == True))
        review_members = res_review.scalars().all()
        
        print(f"Total Members: 266")
        print(f"Calculated:    {calc_count}")
        print(f"Needs Review:  {len(review_members)}")
        
        print("\n--- Breakdown of Needs Review Members ---")
        for m in review_members:
            # Check if net_geometry exists
            res_geom = await db.execute(text("SELECT ST_IsEmpty(net_geometry) FROM members WHERE id = :mid"), {"mid": str(m.id)})
            is_empty = res_geom.scalar()
            
            status = "Empty Geometry (Possibly Total Contact)" if is_empty else "Has Geometry but Area=0"
            print(f"ID: {m.id} | Name: {m.name:5} | Status: {status}")

if __name__ == "__main__":
    asyncio.run(final_audit())
