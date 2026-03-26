import asyncio
import sys
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from src.db.session import get_db_session
from src.db.models import User, Organization, Project

async def main():
    output_path = "backend/debug_users_projects_out.txt"
    async with get_db_session() as session:
        with open(output_path, "w", encoding="utf-8") as f:
            f.write("=== Organizations ===\n")
            orgs = (await session.execute(select(Organization))).scalars().all()
            for org in orgs:
                f.write(f"Org: {org.name} ({org.id})\n")

            f.write("\n=== Users ===\n")
            users = (await session.execute(select(User))).scalars().all()
            for user in users:
                f.write(f"User: {user.email} (ID: {user.id}) - Org: {user.organization_id} - Active: {user.is_active}\n")

            f.write("\n=== Projects ===\n")
            projects = (await session.execute(select(Project))).scalars().all()
            for project in projects:
                f.write(f"Project: {project.name} (ID: {project.id}) - Org: {project.organization_id} - Owner: {project.created_by}\n")
    print(f"Output written to {output_path}")

if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
