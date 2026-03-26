
import asyncio
import sys
import os
import json
sys.path.append(os.getcwd())

from src.db.session import async_session_maker
from src.db.models import Member, Floor, Project
from sqlalchemy import select

async def final_audit():
    # Load JSON real walls labels
    with open('detected_structure.json', 'r', encoding='utf-8') as f:
        json_data = json.load(f)
    
        real_wall_labels = set()
        for floor_name, floor_data in json_data.items():
            for w in floor_data.get("walls", []):
                if "label" in w:
                    real_wall_labels.add(w["label"])
    
    print(f"JSON Real Wall Labels: {sorted(list(real_wall_labels))}")

    async with async_session_maker() as db:
        res_p = await db.execute(select(Project).where(Project.name == "新栄1丁目 (AI Analysis)"))
        project = res_p.scalar_one_or_none()
        
        # All WAL members
        res_m = await db.execute(
            select(Member)
            .join(Floor)
            .where(Floor.project_id == project.id, Member.type == "WAL")
            .order_by(Member.name)
        )
        db_walls = res_m.scalars().all()
        
        print("\n=== THE 17 PROBLEMATIC MEMBERS (from v4.0 report) ===")
        found_17 = 0
        for m in db_walls:
            # We identified these had 0 area or NULL before "fix"
            if m.formwork_area_sfcgal == 0 or m.formwork_area_sfcgal is None or m.needs_review:
                print(f"[{found_17+1}] Name: {m.name} | Area: {m.formwork_area_sfcgal} | ID: {str(m.id)[:8]}... | Reason: {m.review_reason}")
                found_17 += 1

        print(f"\nTotal problematic members found: {found_17}")

        print("\n=== EXCESS WALLS STATUS (The 117 extra) ===")
        excess_count = 0
        for m in db_walls:
            if m.name not in real_wall_labels:
                excess_count += 1
        print(f"Number of walls NOT in JSON 'walls' list: {excess_count}")

if __name__ == "__main__":
    asyncio.run(final_audit())
