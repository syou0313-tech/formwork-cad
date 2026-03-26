import asyncio
import os
import sys

sys.path.append(os.path.join(os.getcwd(), 'backend'))

from sqlalchemy import select
from src.db.session import get_db_session
from src.db.models import Grid

async def main():
    async with get_db_session() as db:
        print("Checking Grids...")
        res = await db.execute(select(Grid))
        grids = res.scalars().all()
        print(f"Total Grids: {len(grids)}")
        for g in grids:
            print(f"  Grid {g.label}: {g.axis_type} at {g.coordinate}")

if __name__ == "__main__":
    asyncio.run(main())
