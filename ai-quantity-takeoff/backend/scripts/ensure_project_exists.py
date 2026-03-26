
import asyncio
import os
import sys

# Current dir is backend/scripts, we need backend/
# Or if run from backend root, just need to ensure it sees app
sys.path.append(os.getcwd())

from app.db.session import async_session
from app.models.project import Project
from sqlalchemy import select
from uuid import UUID

async def check_projects():
    async with async_session() as db:
        result = await db.execute(select(Project))
        projects = result.scalars().all()
        print(f"Total Projects in DB: {len(projects)}")
        for p in projects:
            print(f" - {p.title} (ID: {p.id})")
            
        if len(projects) == 0:
            print("❌ No projects found! Creating a default one...")
            new_p = Project(
                id=UUID("00000000-0000-0000-0000-000000000001"),
                title="Test Project (Seeded)",
                description="Automatically seeded for testing",
                status="active"
            )
            db.add(new_p)
            await db.commit()
            print("✅ Default project created.")

if __name__ == "__main__":
    loop = asyncio.get_event_loop()
    loop.run_until_complete(check_projects())
