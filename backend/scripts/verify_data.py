import asyncio
import sys
import os
from sqlalchemy import select, func

# backend directory provided implicitly if run from backend dir with correct PYTHONPATH
sys.path.append(os.path.join(os.path.dirname(__file__), ".."))

from src.db.session import get_db_session
from src.db.models import Project, Member, Floor, User, Organization

async def verify():
    with open("verify_result.txt", "w", encoding="utf-8") as f:
        f.write("Verifying database content...\n")
        async with get_db_session() as db:
            # Check Orgs & Users
            f.write("\n--- Organizations & Users ---\n")
            orgs = (await db.execute(select(Organization))).scalars().all()
            for org in orgs:
                f.write(f"Org: {org.name} (ID: {org.id})\n")
                users = (await db.execute(select(User).where(User.organization_id == org.id))).scalars().all()
                for u in users:
                    f.write(f"  - User: {u.email} (ID: {u.id}) / PassHash: {u.hashed_password[:10]}...\n")

            f.write("\n--- Projects ---\n")
            # Check Project
            result = await db.execute(select(Project).where(Project.name == "Antigravity Mansion Demo"))
            project = result.scalar_one_or_none()
            
            if not project:
                f.write("❌ Project 'Antigravity Mansion Demo' NOT FOUND in DB!\n")
                # Check any projects
                res = await db.execute(select(Project))
                projects = res.scalars().all()
                f.write(f"Existing projects: {[p.name for p in projects]}\n")
                return

            f.write(f"✅ Project Found: {project.id} ({project.name}) / OrgID: {project.organization_id}\n")
            
            # Check Floors
            result = await db.execute(select(Floor).where(Floor.project_id == project.id))
            floors = result.scalars().all()
            f.write(f"Floors count: {len(floors)}\n")
            
            total_members = 0
            for f_obj in floors:
                # Check Members
                count = await db.scalar(select(func.count(Member.id)).where(Member.floor_id == f_obj.id))
                f.write(f"- {f_obj.name} (Elevation: {f_obj.elevation}): {count} members\n")
                total_members += count
                
            if total_members == 0:
                f.write("⚠️ Project exists but has NO MEMBERS!\n")
            else:
                f.write(f"✅ Total Members Verified: {total_members}\n")

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(verify())
