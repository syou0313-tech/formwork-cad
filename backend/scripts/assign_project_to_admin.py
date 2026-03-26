
import sys
import os
import asyncio
from sqlalchemy import select

# Add backend directory to sys.path
backend_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.append(backend_path)

try:
    from src.db.session import async_session_maker
    from src.db.models import User, Project
except ImportError as e:
    print(f"ImportError: {e}")
    sys.exit(1)

async def assign_project():
    async with async_session_maker() as db:
        try:
            # 1. Get Admin User
            email = "admin@example.com"
            result = await db.execute(select(User).where(User.email == email))
            user = result.scalar_one_or_none()
            
            if not user:
                print(f"User {email} not found. Run create_admin.py first.")
                return

            print(f"Admin User: {user.email} (Org: {user.organization_id})")

            # 2. Get Project
            project_name = "新栄1丁目 (AI Analysis)"
            result = await db.execute(select(Project).where(Project.name == project_name))
            project = result.scalar_one_or_none()
            
            if not project:
                print(f"Project '{project_name}' not found.")
                # List all projects
                all_projs = (await db.execute(select(Project))).scalars().all()
                print("Available projects:")
                for p in all_projs:
                    print(f"- {p.name} (Org: {p.organization_id})")
                return

            print(f"Project found: {project.name} (Current Org: {project.organization_id})")

            # 3. Update Organization
            if project.organization_id != user.organization_id:
                print(f"Updating project organization to {user.organization_id}...")
                project.organization_id = user.organization_id
                await db.commit()
                print("Update complete.")
            else:
                print("Project is already assigned to the correct organization.")
            
        except Exception as e:
            print(f"Error: {e}")
            await db.rollback()

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(assign_project())
