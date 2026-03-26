
import asyncio
import sys
import os
import uuid
from sqlalchemy import select, update
# from passlib.context import CryptContext (Removed: incompatible with newer bcrypt)

# Path setup
sys.path.append(os.path.join(os.path.dirname(__file__), '..'))

from src.db.session import async_session_maker
from src.db.models import User, Organization, Project
# Use the app's own security module
from src.core.security import get_password_hash

# pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto") (Removed)

async def setup_demo():
    print("=== Demo User Setup ===")
    async with async_session_maker() as db:
        # 1. Ensure Organization
        stmt = select(Organization).where(Organization.name == "Demo Corp")
        org = (await db.execute(stmt)).scalars().first()
        if not org:
            org = Organization(id=uuid.uuid4(), name="Demo Corp", slug="demo-corp")
            db.add(org)
            await db.commit()
            print("Created Organization: Demo Corp")
        else:
            print(f"Found Organization: {org.name}")

        # 2. Ensure User
        email = "demo@example.com"
        password = "demo123"
        hashed = get_password_hash(password)
        
        stmt_u = select(User).where(User.email == email)
        user = (await db.execute(stmt_u)).scalars().first()
        
        if not user:
            user = User(
                id=uuid.uuid4(), 
                email=email, 
                hashed_password=hashed,
                organization_id=org.id,
                full_name="Demo User",
                role="admin"
            )
            db.add(user)
            await db.commit()
            print(f"Created User: {email} / {password}")
        else:
            # Update password just in case
            user.hashed_password = hashed
            await db.commit()
            print(f"Updated User: {email} / {password}")

        # 3. Link Project
        p_name = "新栄1丁目 (AI Analysis)"
        stmt_p = select(Project).where(Project.name == p_name)
        project = (await db.execute(stmt_p)).scalars().first()
        
        if project:
            project.organization_id = org.id
            project.created_by = user.id
            await db.commit()
            print(f"Linked Project '{p_name}' to User '{email}'")
        else:
            print(f"WARNING: Project '{p_name}' not found!")

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(setup_demo())
