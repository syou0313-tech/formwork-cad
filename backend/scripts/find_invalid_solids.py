
import asyncio
import sys
import os

# Add the project root directory to python path
current_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.abspath(os.path.join(current_dir, '..'))
sys.path.insert(0, project_root)

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from src.config import settings

async def find_invalid():
    db_url = settings.DATABASE_URL.replace('postgresql://', 'postgresql+asyncpg://')
    engine = create_async_engine(db_url, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    
    async with async_session() as db:
        # Get project
        res = await db.execute(text("SELECT id FROM projects ORDER BY created_at DESC LIMIT 1"))
        pid = res.scalar()
        print(f"Project ID: {pid}")

        # Get all IDs first
        print("Fetching all member IDs...")
        res = await db.execute(text("SELECT m.id, type FROM members m JOIN floors f ON m.floor_id = f.id WHERE f.project_id = :pid AND solid_geometry IS NOT NULL"), {"pid": pid})
        members = res.fetchall()
        print(f"Checking {len(members)} members one by one...")

        for i, m in enumerate(members):
            try:
                # Check IsValid
                # We use a new transaction for safety if needed, but here just individual queries
                # Note: ST_IsValid might crash, so we wrap in try/except logic
                # But asyncpg might invalidate the session if an error occurs. 
                # Ideally we want to check ST_Volume as that was the one crashing verification
                
                await db.execute(text("SELECT ST_Volume(solid_geometry) FROM members WHERE id = :id"), {"id": m.id})
                
                # Also check net_geometry
                await db.execute(text("SELECT ST_Volume(net_geometry) FROM members WHERE id = :id AND net_geometry IS NOT NULL"), {"id": m.id})
                
                if (i + 1) % 100 == 0:
                    print(f"  Checked {i + 1}/{len(members)}...")
                    
            except Exception as e:
                print(f"\n[FOUND BAD MEMBER]")
                print(f"ID: {m.id}, Type: {m.type}")
                print(f"Error: {e}")
                
                try:
                    # Get details
                    r2 = await db.execute(text("SELECT ST_AsText(geometry) as wkt, height, pos_z FROM members WHERE id = :id"), {"id": m.id})
                    info = r2.fetchone()
                    print(f"WKT: {info.wkt}")
                    print(f"Height: {info.height}, PosZ: {info.pos_z}")
                except Exception as e2:
                    print(f"Could not retrieve details: {e2}")
                
                # We found one, maybe continue to find others? Or stop?
                # Let's continue but maybe we need to rollback?
                # In asyncpg/sqlalchemy, if a transaction has an error, it must be rolled back.
                await db.rollback()

if __name__ == "__main__":
    asyncio.run(find_invalid())
