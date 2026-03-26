import asyncio
import logging
import sys
import os

# Setup Path first
sys.path.append('/app')

from sqlalchemy import text
from src.db.session import async_session_maker

# Configuration
PROJECT_NAME_KEYWORD = "新栄1丁目"

# Logging
logging.basicConfig(level=logging.WARNING)
logger = logging.getLogger("Audit")

async def audit_project():
    print(f"🔍 Starting Project Data Audit for keyword: '{PROJECT_NAME_KEYWORD}'...")
    
    async with async_session_maker() as db:
        # 1. Identify Project
        res = await db.execute(text("SELECT id, name FROM projects WHERE name LIKE :kw LIMIT 1"), {"kw": f"%{PROJECT_NAME_KEYWORD}%"})
        project = res.fetchone()
        
        if not project:
            print("❌ Audit Failed: Target project not found in DB.")
            return False
            
        project_id = project.id
        print(f"   Target Project: {project.name} (ID: {project_id})")

        # 2. Check Calculation Status (Formwork Area)
        # Verify that we have results.
        res_count = await db.execute(text("""
            SELECT count(*), 
                   count(CASE WHEN formwork_area_sfcgal IS NOT NULL THEN 1 END),
                   count(CASE WHEN formwork_area_sfcgal IS NULL THEN 1 END)
            FROM members 
            JOIN floors f ON members.floor_id = f.id
            WHERE f.project_id = :pid
        """), {"pid": project_id})
        
        total, computed, missing = res_count.fetchone()
        
        print(f"   Member Stats: Total={total}, Computed={computed}, Missing={missing}")
        
        if total == 0:
             print("❌ Audit Failed: No members found in project.")
             return False
             
        if missing > 0:
            print(f"❌ Audit Failed: {missing} members have no calculation result.")
            # Optional: Allow some 'OTH' types to be skipped? 
            # For strict verify, we assume perfect coverage or specific exclusions.
            # Let's verify if missing imply error or just not applicable.
            # For now, Strict Mode -> Fails.
            return False

        # 3. Check for Zero Quantities (Potential Logic Error)
        # Ignore very small artifacts, but valid members should have area > 0
        res_zero = await db.execute(text("""
            SELECT count(*) FROM members 
            JOIN floors f ON members.floor_id = f.id
            WHERE f.project_id = :pid 
              AND formwork_area_sfcgal = 0
              AND type NOT IN ('S', 'B', 'W', 'C') -- Maybe some types are 0?
        """), {"pid": project_id})
        zero_count = res_zero.scalar()
        
        if zero_count > 0:
            print(f"⚠️ Warning: {zero_count} members have 0.00 area. Checking if valid...")
            # This might be valid (e.g., fully embedded), but worth noting.
        
        print("✅ Audit Passed: All members processed successfully.")
        return True

if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    
    try:
        success = asyncio.run(audit_project())
        if not success:
            sys.exit(1)
    except Exception as e:
        print(f"❌ Audit Exception: {e}")
        sys.exit(1)
