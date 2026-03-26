
import asyncio
import sys
import os
from sqlalchemy import select

# パス解決
sys.path.append(os.path.join(os.path.dirname(__file__), ".."))

from src.db.session import get_db_session
from src.db.models import Project

async def get_id():
    async with get_db_session() as db:
        result = await db.execute(select(Project).where(Project.name == "Antigravity Complex Test"))
        project = result.scalar_one_or_none()
        if project:
            print(f"PROJECT_ID={project.id}")
        else:
            print("PROJECT_ID=NOT_FOUND")

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(get_id())
