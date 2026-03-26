
import asyncio
import logging
import sys

# Setup Path
sys.path.append('/app')

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from src.config import settings
from src.services.spatial_calculation_service import SpatialCalculationService

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

async def run_calc():
    db_url = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(db_url, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with async_session() as db:
        # Get latest project
        res = await db.execute(text("SELECT id, name FROM projects ORDER BY created_at DESC LIMIT 1"))
        project = res.fetchone()
        if not project:
            print("No project found.")
            return

        pid = project.id
        print(f"Running Calculation for: {project.name} ({pid})")

        service = SpatialCalculationService()
        
        # 0. Generate 2D Polygons (Crucial Step!)
        print("Generating 2D Polygons...")
        await service.generate_polygons_from_params(db, pid)
        
        # 1. Generate Solids
        print("Generating Solids...")
        await service.generate_solids(db, pid)
        
        # 2. Resolve Self-Conflicts (The overlapping slabs!)
        print("Resolving Self-Conflicts...")
        await service.resolve_same_type_conflicts(db, pid)
        
        # 3. Calculate Net Geometries (Inter-type conflicts)
        print("Calculating Net Geometries...")
        await service.calculate_net_geometries(db, pid)
        
        # 4. Calculate Quantities
        print("Calculating Quantities...")
        await service.calculate_quantities(db, pid)

        await db.commit()
        print("Calculation Complete.")

if __name__ == "__main__":
    asyncio.run(run_calc())
