
import asyncio
import sys
import os
sys.path.append(os.getcwd())

from src.db.session import async_session_maker
from src.db.models import CalculationHistory, Snapshot, Member
from sqlalchemy import select

async def find_baseline():
    async with async_session_maker() as db:
        print("--- Checking Calculation Histories ---")
        # Search for exact or near match of the reported area
        res = await db.execute(select(CalculationHistory).where(CalculationHistory.total_formwork_area >= 2157.23, CalculationHistory.total_formwork_area <= 2157.25))
        histories = res.scalars().all()
        for h in histories:
            print(f"FOUND History: ID={h.id}, Area={h.total_formwork_area}, Created={h.created_at}")
            
        print("\n--- Checking Snapshots ---")
        res_s = await db.execute(select(Snapshot))
        snapshots = res_s.scalars().all()
        for s in snapshots:
            if "v4" in s.name.lower() or "final" in s.name.lower():
                print(f"FOUND Snapshot: ID={s.id}, Name={s.name}, Created={s.created_at}")
            # Check if area is mentioned in description
            if s.description and "2157" in s.description:
                print(f"FOUND Snapshot (Desc match): ID={s.id}, Name={s.name}")

        if not histories and not snapshots:
            print("No direct database matches found for 2157.24 m2.")

if __name__ == "__main__":
    asyncio.run(find_baseline())
