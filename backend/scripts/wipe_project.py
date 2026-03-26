
import asyncio
import sys
import os
from sqlalchemy import select
from uuid import UUID

# パス解決
sys.path.append(os.path.join(os.path.dirname(__file__), ".."))

from src.db.session import get_db_session
from src.db.models import Project

PROJECT_NAME = "Antigravity Showcase (High Density)"

async def main():
    print(f"=== Antigravity: Wiping Project '{PROJECT_NAME}' ===")
    
    deleted_count = 0
    
    async with get_db_session() as db:
        # Loop until no duplicates remain
        while True:
            result = await db.execute(select(Project).where(Project.name == PROJECT_NAME))
            projects = result.scalars().all()
            
            if not projects:
                break
                
            print(f"Found {len(projects)} projects with name '{PROJECT_NAME}'. Deleting...")
            
            for proj in projects:
                print(f"  Deleting Project ID: {proj.id}")
                await db.delete(proj)
                deleted_count += 1
            
            await db.commit()
            
    print(f"=== Wipe Complete. Deleted {deleted_count} projects. ===")

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
