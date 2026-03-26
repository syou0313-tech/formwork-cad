import asyncio
from uuid import UUID
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from src.services.spatial_calculation_service import SpatialCalculationService
from src.config import settings

async def main():
    db_url = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(db_url)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with async_session() as session:
        pid = UUID('7379431c-8fee-4809-b1bc-88548f6c0c29')
        print(f"Target Project: {pid}")

        print("1. Generating 2D Polygons from Params (Repair)...")
        c0 = await SpatialCalculationService.generate_polygons_from_params(session, pid)
        print(f"   -> {c0} polygons generated/repaired.")

        print("2. Generating Solids (with SnapToGrid & Z-Translate)...")
        c1 = await SpatialCalculationService.generate_solids(session, pid)
        print(f"   -> {c1} solids generated.")

        print("3. Calculating Net Geometries (Priority + SameType)...")
        c2 = await SpatialCalculationService.calculate_net_geometries(session, pid)
        print(f"   -> {c2} members updated.")

        print("3. Calculating Formwork Quantities...")
        c3 = await SpatialCalculationService.calculate_quantities(session, pid)
        print(f"   -> {c3} quantities calculated.")

    await engine.dispose()

if __name__ == "__main__":
    asyncio.run(main())
