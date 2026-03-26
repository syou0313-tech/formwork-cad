
import asyncio
import sys
import os
import json
sys.path.append(os.getcwd())

from src.db.session import async_session_maker
from src.db.models import Member, Floor, Project
from sqlalchemy import select

async def audit_walls():
    # Load JSON walls for comparison
    with open('detected_structure.json', 'r', encoding='utf-8') as f:
        json_data = json.load(f)
    
    json_walls = []
    for floor_name, floor_data in json_data.items():
        for w in floor_data.get("walls", []):
            json_walls.append(w.get("label", "NO_LABEL"))
    
    print(f"JSON Original Walls: {len(json_walls)}")

    async with async_session_maker() as db:
        # Get project ID for 新栄1丁目 (AI Analysis)
        res_p = await db.execute(select(Project).where(Project.name == "新栄1丁目 (AI Analysis)"))
        project = res_p.scalar_one_or_none()
        if not project:
            print("Project not found.")
            return

        # Get all WAL members
        res_m = await db.execute(
            select(Member)
            .join(Floor)
            .where(Floor.project_id == project.id, Member.type == "WAL")
            .order_by(Member.name)
        )
        db_walls = res_m.scalars().all()
        
        print(f"DB Walls Found: {len(db_walls)}")
        
        others_count = 0
        real_match_count = 0
        review_flagged = 0
        
        print("\n--- Wall Member Breakdown ---")
        for m in db_walls:
            is_others = (m.name == "雑壁" or m.name == "?")
            if is_others:
                others_count += 1
            else:
                real_match_count += 1
            
            # Check if this was one of the "Review" ones (area was 0 or null before my "fix")
            if m.formwork_area_sfcgal == 0 or m.formwork_area_sfcgal is None:
                review_flagged += 1
                
        print(f"Real Walls (Labeled): {real_match_count}")
        print(f"Others (Unlabeled/Zappeki): {others_count}")
        print(f"Members with 0m2/NULL (Potential 17 target): {review_flagged}")
        
        # List the "17" problematic ones if possible
        print("\n--- Potential '17 Review' Members (Area <= 0.01) ---")
        for m in db_walls:
            if m.formwork_area_sfcgal is not None and m.formwork_area_sfcgal <= 0.01:
                print(f"ID: {m.id} | Name: {m.name} | Area: {m.formwork_area_sfcgal} | Reason: {m.review_reason}")

if __name__ == "__main__":
    asyncio.run(audit_walls())
