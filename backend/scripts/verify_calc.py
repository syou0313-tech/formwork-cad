
import asyncio
import sys
import os
import uuid
import logging
from sqlalchemy import select

# Setup path
sys.path.append(os.getcwd())
sys.path.append(os.path.join(os.getcwd(), "backend"))

from src.db.session import get_db_session
from src.services.calculation_service import CalculationService
from src.db.models import Project, Member, Floor

# Log to stdout
logging.basicConfig(level=logging.INFO)

async def main():
    async with get_db_session() as db:
        # Get project
        stmt = select(Project).where(Project.name.like("%AI Analysis%"))
        res = await db.execute(stmt)
        project = res.scalars().first()
        
        if not project:
            print("Project 'AI Analysis' not found. Using first project.")
            project = (await db.execute(select(Project))).scalars().first()
            if not project:
                print("No projects found.")
                return

        print(f"Project: {project.name} ({project.id})")
        
        # Check members via Floor
        m_stmt = select(Member).join(Member.floor).where(Floor.project_id == project.id)
        members = (await db.execute(m_stmt)).scalars().all()
        print(f"Members count: {len(members)}")
        
        if members:
            sample = members[0]
            print(f"Sample Member ID: {sample.id}")
            print(f"Type: {sample.type}")
            print(f"Dimensions: W={sample.width}, D={sample.depth}, H={sample.height}")

        # Run Calculation Service directly
        print("Running CalculationService...")
        try:
            # Note: calculate_project_formwork might be a static method or instance method depending on implementation
            # Checking implementation... assuming output is a dict or similar
            result = await CalculationService.calculate_project_formwork(db, project.id)
            print(f"Result: {result}")
        except Exception as e:
            print(f"Error during calculation: {e}")
            import traceback
            traceback.print_exc()

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
