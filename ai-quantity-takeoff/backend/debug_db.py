import asyncio
from sqlalchemy import select, func, text
from app.db.database import async_session_maker
from app.models.spatial import SpatialColumn, SpatialBeam, SpatialWall, SpatialSlab

async def check():
    async with async_session_maker() as db:
        print('Checking projects table...')
        result = await db.execute(text("SELECT id, name FROM projects"))
        projects = result.all()
        print(f"Total projects found: {len(projects)}")
        for row in projects:
            print(f"Project in Table: {row[0]} - {row[1]}")
            print("-" * 20)

        print('Checking distinct project_ids in spatial tables...')
        
        stmt = select(SpatialColumn.project_id, func.count(SpatialColumn.id)).group_by(SpatialColumn.project_id)
        result = await db.execute(stmt)
        print("--- SpatialColumn ---")
        for row in result.all():
            print(f"Project ID: {row[0]}, Count: {row[1]}")

        stmt = select(SpatialBeam.project_id, func.count(SpatialBeam.id)).group_by(SpatialBeam.project_id)
        result = await db.execute(stmt)
        print("--- SpatialBeam ---")
        for row in result.all():
            print(f"Project ID: {row[0]}, Count: {row[1]}")

if __name__ == "__main__":
    asyncio.run(check())
