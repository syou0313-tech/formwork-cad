import asyncio
from app.db.database import async_session_maker
from app.models.application import Project
from sqlalchemy import select

async def verify():
    async with async_session_maker() as db:
        print("Checking database connection...")
        try:
            # 1. Test Project Creation
            print("Creating test project...")
            new_project = Project(name="Internal Verify", description="Created by internal script")
            db.add(new_project)
            await db.commit()
            await db.refresh(new_project)
            print(f"✅ Project created: {new_project.id}")
            
            # 2. Verify Timestamps
            if new_project.created_at is None:
                raise Exception("created_at is None!")
            print(f"✅ created_at is valid: {new_project.created_at}")

            # 3. Read it back
            result = await db.execute(select(Project).where(Project.id == new_project.id))
            p = result.scalar_one()
            print(f"✅ Project read back success: {p.name}")
            
        except Exception as e:
            print(f"❌ Verification Failed: {str(e)}")
            exit(1)

if __name__ == "__main__":
    asyncio.run(verify())
