
import asyncio
import sys
import os

# Add backend directory to sys.path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

# Set local DB URL (Try default postgres credentials)
os.environ["DATABASE_URL"] = "postgresql+asyncpg://postgres:postgres@localhost:5432/formwork_db"

from app.db.database import get_db
from app.models.spatial_graph import SpatialNode
from sqlalchemy import select

async def main():
    async for session in get_db():
        result = await session.execute(select(SpatialNode.project_id).limit(1))
        pid = result.scalar()
        if pid:
            print(pid)
        else:
            print("No projects found in spatial_nodes")
        break

if __name__ == "__main__":
    asyncio.run(main())
