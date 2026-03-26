
import asyncio
import os
import sys
from sqlalchemy import select, func, text

# Add backend directory to path
sys.path.append(os.getcwd())

from app.db.database import async_session_maker
from app.models.spatial import SpatialColumn, SpatialBeam, SpatialWall, SpatialSlab

async def audit_distribution():
    async with async_session_maker() as session:
        print("📊 Database Spatial Data Distribution Audit")
        print("=" * 60)

        tables = [
            ('Columns', SpatialColumn),
            ('Beams', SpatialBeam),
            ('Walls', SpatialWall),
            ('Slabs', SpatialSlab)
        ]

        for name, model in tables:
            print(f"\n[{name}]")
            # Group by Project ID
            stmt = select(model.project_id, func.count(model.id)).group_by(model.project_id)
            result = await session.execute(stmt)
            rows = result.all()
            
            if not rows:
                print("  (No data found)")
            
            total = 0
            for pid, count in rows:
                pid_str = str(pid) if pid else "None (Orphaned)"
                print(f"  Project {pid_str}: {count}")
                total += count
            
            print(f"  Total: {total}")

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(audit_distribution())
