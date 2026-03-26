
import asyncio
import sys
import os
sys.path.append(os.getcwd())

from src.db.session import async_session_maker
from src.db.models import CalculationHistory, Project, Floor, Member
from sqlalchemy import select, func

async def list_history():
    async with async_session_maker() as db:
        res = await db.execute(select(CalculationHistory, Project).join(Project).order_by(CalculationHistory.created_at.desc()))
        histories = res.all()
        print("=== Calculation History Audit ===")
        for h, p in histories:
            print(f"Date: {h.created_at} | Project: {p.name} | Total Area: {h.total_formwork_area}")
            # Count members at that time (if possible) or just show area
            
        print("\n=== Current Project Member Counts ===")
        res_p = await db.execute(select(Project))
        projects = res_p.scalars().all()
        for p in projects:
            res_m = await db.execute(select(Member.type, func.count(Member.id)).join(Floor).where(Floor.project_id == p.id).group_by(Member.type))
            counts = res_m.all()
            print(f"Project: {p.name} ({p.id})")
            for m_type, count in counts:
                print(f"  - {m_type}: {count}")

if __name__ == "__main__":
    asyncio.run(list_history())
