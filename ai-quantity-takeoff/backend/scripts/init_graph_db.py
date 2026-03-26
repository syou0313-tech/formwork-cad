
import asyncio
import sys
import os

# Add backend directory to sys.path to allow imports from app
sys.path.append(os.path.join(os.path.dirname(__file__), '..'))

from app.db.database import engine, Base
from app.models.spatial_graph import SpatialNode, SpatialEdge

# Import existing models so Base knows about them (optional but good practice to avoid errors if relations exist)
from app.models.spatial import SpatialColumn

async def create_tables():
    print("Creating tables...")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    print("Tables created successfully.")
    await engine.dispose()

if __name__ == "__main__":
    asyncio.run(create_tables())
