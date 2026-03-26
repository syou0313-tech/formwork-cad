
import asyncio
import sys
import os

# Add backend directory to sys.path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.db.database import engine
from app.db.database import Base # Import Base directly from database.py to be safe
# from app.models.spatial import Base # Don't rely on this re-export if unsure
from app.models.spatial import Base, SpatialSlabStep  # Import new model to ensure it's registered
# Import other models to ensure relationships are valid
from app.models.spatial import MemberMaster, SpatialSlab, FloorMaster

async def create_tables():
    print("Creating all tables in database...")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    print("Tables created successfully.")
    
if __name__ == "__main__":
    asyncio.run(create_tables())
