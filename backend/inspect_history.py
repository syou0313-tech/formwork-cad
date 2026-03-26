
import asyncio
import sys
import os
sys.path.append(os.getcwd())

from src.db.session import async_session_maker
from src.db.models import CalculationHistory, Project
from sqlalchemy import select

async def inspect():
    async with async_session_maker() as db:
        proj = (await db.execute(select(Project).where(Project.name.like('%新栄1丁目%')))).scalars().first()
        if not proj:
            print("Project not found")
            return
            
        print(f"Project: {proj.name}")
        res = await db.execute(select(CalculationHistory).where(CalculationHistory.project_id == proj.id).order_by(CalculationHistory.created_at.desc()))
        histories = res.scalars().all()
        for h in histories:
            print(f"Date: {h.created_at} | Area: {h.total_formwork_area}")

if __name__ == "__main__":
    asyncio.run(inspect())
