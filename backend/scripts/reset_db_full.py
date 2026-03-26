import asyncio
import os
import sys

sys.path.append(os.path.join(os.getcwd(), 'backend'))

from sqlalchemy import delete
from src.db.session import get_db_session
from src.db.models import Project, Floor, Member

async def main():
    async with get_db_session() as db:
        print("Resetting database...")

        # Import all potential models to ensure we can delete them
        from src.db.models import CalculationHistory, Snapshot, Grid, Member, Floor, Project

        # Delete in order of dependency (Children first)
        print("  Deleting Members...")
        await db.execute(delete(Member))
        
        print("  Deleting Grids...")
        await db.execute(delete(Grid)) # Member references Grid, so Member first

        print("  Deleting Snapshots...")
        await db.execute(delete(Snapshot))

        print("  Deleting Histories...")
        await db.execute(delete(CalculationHistory))
        
        print("  Deleting Floors...")
        await db.execute(delete(Floor))
        
        print("  Deleting Projects...")
        await db.execute(delete(Project))
        
        await db.commit()
        print("All projects and related data deleted.")

if __name__ == "__main__":
    asyncio.run(main())
