
import asyncio
import os
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

async def main():
    db_url = os.environ.get("DATABASE_URL")
    if not db_url:
        print("DATABASE_URL not set")
        return
        
    if "postgresql://" in db_url and "asyncpg" not in db_url:
        db_url = db_url.replace("postgresql://", "postgresql+asyncpg://")
        
    engine = create_async_engine(db_url)
    
    # Target Project ID from the last log
    project_id = '00661a20-648b-4374-ab89-d024dfb63b85' 

    async with engine.connect() as conn:
        print(f"Checking Project: {project_id}")
        
        # 1. Total Members
        res = await conn.execute(text("SELECT COUNT(*) FROM members m JOIN floors f ON m.floor_id = f.id WHERE f.project_id = :pid"), {"pid": project_id})
        total = res.scalar()
        print(f"Total Members: {total}")

        # 2. Members with valid net_geometry
        res = await conn.execute(text("SELECT COUNT(*) FROM members m JOIN floors f ON m.floor_id = f.id WHERE f.project_id = :pid AND m.net_geometry IS NOT NULL"), {"pid": project_id})
        valid_net = res.scalar()
        print(f"Members with net_geometry: {valid_net}")

        # 3. Sample net_geometry Type
        if valid_net > 0:
            res = await conn.execute(text("SELECT ST_GeometryType(m.net_geometry), ST_AsText(m.net_geometry) FROM members m JOIN floors f ON m.floor_id = f.id WHERE f.project_id = :pid AND m.net_geometry IS NOT NULL LIMIT 1"), {"pid": project_id})
            row = res.fetchone()
            print(f"Sample Type: {row[0]}")
            print(f"Sample WKT (100 chars): {row[1][:100]}...")
        
        # 4. Check if solid_geometry exists
        res = await conn.execute(text("SELECT COUNT(*) FROM members m JOIN floors f ON m.floor_id = f.id WHERE f.project_id = :pid AND m.solid_geometry IS NOT NULL"), {"pid": project_id})
        valid_solid = res.scalar()
        print(f"Members with solid_geometry: {valid_solid}")

    await engine.dispose()

if __name__ == "__main__":
    asyncio.run(main())
