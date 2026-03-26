
import asyncio
import os
import sys
from uuid import uuid4

# Add valid path
sys.path.append(os.path.join(os.getcwd(), 'src'))

from fast_depends import Inject
from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker

from src.db.models import User, Project
from src.core.security import get_password_hash
from src.services.calculation_service import CalculationService

# Mock Dependencies
DATABASE_URL = "postgresql+asyncpg://postgres:postgres@localhost:5432/formwork"

engine = create_async_engine(DATABASE_URL, echo=True)
AsyncSessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

async def main():
    async with AsyncSessionLocal() as db:
        print("--- Diagnostic Start ---")
        
        # 1. Get User
        result = await db.execute(select(User).limit(1))
        user = result.scalar_one_or_none()
        if not user:
            print("No user found. Cannot proceed.")
            return

        print(f"User: {user.email} ({user.id})")

        # 2. Get or Create Project
        result = await db.execute(select(Project).limit(1))
        project = result.scalar_one_or_none()
        
        if not project:
            print("Creating test project...")
            project = Project(
                name="Debug Project",
                organization_id=user.organization_id,
                created_by=user.id
            )
            db.add(project)
            await db.commit()
            print(f"Created Project: {project.id}")
        else:
            print(f"Using Project: {project.id}")

        # 3. Call Calculation Service DIRECTLY (Simulate Endpoint Logic)
        print("Calling CalculationService.get_formwork_report...")
        try:
            report = await CalculationService.get_formwork_report(db, project.id, "standard")
            print("Calculation Report Retrieved Successfully!")
            print(f"Total Area: {report.get('total_formwork_area')}")
        except Exception as e:
            print(f"!! Service Call Failed: {e}")
            import traceback
            traceback.print_exc()

if __name__ == "__main__":
    asyncio.run(main())
