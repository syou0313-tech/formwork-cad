
import asyncio
import os
import sys
import uuid
from sqlalchemy import select, update, func
from sqlalchemy.dialects.postgresql import UUID

# Ensure we can import from app
sys.path.append(os.getcwd())

from app.db.database import async_session_maker
from app.models.application import Project
from app.models.spatial import SpatialColumn, SpatialBeam, SpatialWall, SpatialSlab

# Target Project ID (User is seeing this in UI)
TARGET_PROJECT_ID = uuid.UUID('00000000-0000-0000-0000-000000000001')

async def fix_data():
    async with async_session_maker() as session:
        print(f"🔧 Fixing data for Project ID: {TARGET_PROJECT_ID}")

        # 1. Check/Create Project
        result = await session.execute(select(Project).where(Project.id == TARGET_PROJECT_ID))
        project = result.scalar_one_or_none()

        if not project:
            print("⚠️ Project not found. Creating...")
            project = Project(
                id=TARGET_PROJECT_ID,
                name="Repair Project (00...00)",
                description="Automatically restored by Antigravity",
                status="active"
            )
            session.add(project)
            await session.commit()
            print("✅ Project created.")
        else:
            print("✅ Project already exists.")

        # 2. Re-assign Spatial Data
        # We assume ANY data in the DB belongs to this project for now (Single User Mode assumption)
        tables = [
            ('Columns', SpatialColumn),
            ('Beams', SpatialBeam),
            ('Walls', SpatialWall),
            ('Slabs', SpatialSlab)
        ]

        for name, model in tables:
            # Count total
            count_res = await session.execute(select(func.count(model.id)))
            total = count_res.scalar()
            
            # Count belonging to target
            target_res = await session.execute(select(func.count(model.id)).where(model.project_id == TARGET_PROJECT_ID))
            target_count = target_res.scalar()

            print(f"📊 {name}: Total {total}, In Target {target_count}")

            if total > target_count:
                print(f"🔄 Re-assigning {total - target_count} {name} to target project...")
                await session.execute(
                    update(model).values(project_id=TARGET_PROJECT_ID)
                )
                await session.commit()
                print(f"✅ {name} updated.")
            else:
                print(f"✅ {name} are all correct.")

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(fix_data())
