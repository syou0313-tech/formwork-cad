
import os
import sys
import json
from uuid import UUID

# Add backend to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from app.models.spatial import MemberMaster
from app.db.database import Base

# DB Connection
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/formwork_db")
engine = create_engine(DATABASE_URL.replace("+asyncpg", ""))

def seed_from_json():
    project_id = "00000000-0000-0000-0000-000000000001"
    json_path = os.path.join(os.path.dirname(__file__), "..", "shinei_extracted_windows.json")
    
    if not os.path.exists(json_path):
        print(f"[ERROR] JSON file not found: {json_path}")
        return

    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    with Session(engine) as session:
        print(f"[INFO] Processing {len(data)} items for Project {project_id}...")
        
        added_count = 0
        skipped_count = 0
        
        for item in data:
            code = item["member_name"] # e.g. "AW-1"
            
            # Check for existing
            existing = session.query(MemberMaster).filter(
                MemberMaster.project_id == project_id,
                MemberMaster.member_code == code
            ).first()
            
            if existing:
                print(f"  [SKIP] {code} already exists.")
                skipped_count += 1
                continue
                
            # Create new
            member_type_map = {
                "Window": "window",
                "Door": "door"
            }
            m_type = member_type_map.get(item["member_type"], "other")
            
            new_member = MemberMaster(
                project_id=project_id,
                member_code=code,
                member_type=m_type, # lowercase
                member_name=code,   # Use code as name for now
                width_mm=item["width"],
                height_mm=item["height"],
                specifications={"raw_text": item["specifications"]},
                detected_by_ai=True,
                verified_by_user=True, # User approved extraction
                ai_confidence=0.9
            )
            session.add(new_member)
            print(f"  [ADD] {code} (W={item['width']}, H={item['height']})")
            added_count += 1
            
        session.commit()
        print("="*60)
        print(f"Job Complete: Added {added_count}, Skipped {skipped_count}")

if __name__ == "__main__":
    seed_from_json()
