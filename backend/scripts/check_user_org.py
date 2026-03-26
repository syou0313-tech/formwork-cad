import asyncio
import sys
import os

sys.path.append(os.getcwd())

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from src.config import settings

async def check_user_org():
    db_url = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(db_url, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with async_session() as db:
        # Check user
        result = await db.execute(text("""
            SELECT u.id, u.email, u.organization_id, o.name as org_name
            FROM users u
            LEFT JOIN organizations o ON u.organization_id = o.id
            WHERE u.email = 'admin@example.com'
        """))
        user = result.fetchone()
        
        if user:
            print(f"User ID: {user[0]}")
            print(f"Email: {user[1]}")
            print(f"Organization ID: {user[2]}")
            print(f"Organization Name: {user[3]}")
            
            # Check projects for this org
            result = await db.execute(text("""
                SELECT id, name, organization_id FROM projects WHERE organization_id = :org_id
            """), {"org_id": user[2]})
            projects = result.fetchall()
            print(f"\nProjects in this org: {len(projects)}")
            for p in projects:
                print(f"  - {p[1]} (org_id: {p[2]})")
                
            # Check all projects
            result = await db.execute(text("SELECT id, name, organization_id FROM projects"))
            all_projects = result.fetchall()
            print(f"\nAll projects: {len(all_projects)}")
            for p in all_projects:
                print(f"  - {p[1]} (org_id: {p[2]})")
        else:
            print("User not found")

if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(check_user_org())
