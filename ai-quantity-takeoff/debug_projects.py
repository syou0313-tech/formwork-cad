
import asyncio
import os
import sys

# Add backend directory to path
sys.path.append(os.path.join(os.getcwd(), 'backend'))

from app.db.database import async_session_maker
from app.models.project import Project
from sqlalchemy import select

async def check_projects():
    async with async_session_maker() as session:
        result = await session.execute(select(Project))
        projects = result.scalars().all()
        print(f"Total Projects: {len(projects)}")
        for p in projects:
            print(f"ID: {p.id}, Name: {p.name}, Status: {p.status}")

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(check_projects())
