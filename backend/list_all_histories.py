
import asyncio
import sys
import os
sys.path.append(os.getcwd())

from src.db.session import async_session_maker
from src.db.models import CalculationHistory, Project
from sqlalchemy import select

async def inspect():
    async with async_session_maker() as db:
        res = await db.execute(select(CalculationHistory, Project).join(Project))
        histories = res.all()
        print(f"{'Date':20} | {'Project':30} | {'Area':10} | {'Volume':10}")
        print("-" * 80)
        for h, p in histories:
            print(f"{str(h.created_at):20} | {p.name:30} | {h.total_formwork_area:10} | {h.total_concrete_volume:10}")

if __name__ == "__main__":
    asyncio.run(inspect())
