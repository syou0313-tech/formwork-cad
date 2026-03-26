
import os
import sys
from sqlalchemy import create_engine, text

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/formwork_db")
engine = create_engine(DATABASE_URL.replace("+asyncpg", ""))

def verify_db():
    project_id = "00000000-0000-0000-0000-000000000001"
    
    with engine.connect() as conn:
        print("[INFO] Querying MemberMaster for AI detected windows...")
        result = conn.execute(text(f"""
            SELECT member_code, width_mm, height_mm, specifications 
            FROM member_master 
            WHERE project_id = '{project_id}' 
            AND detected_by_ai = true
            AND member_type IN ('window', 'door')
            ORDER BY member_code
        """))
        
        rows = list(result.mappings())
        print(f"[INFO] Found {len(rows)} records:")
        for row in rows:
            print(f"  - {row['member_code']}: W={row['width_mm']}, H={row['height_mm']}")
            
        if len(rows) > 0:
            print("[SUCCESS] Data verification passed.")
        else:
            print("[WARNING] No records found.")

if __name__ == "__main__":
    verify_db()
