
import sys
import os
import asyncio
import bcrypt
from sqlalchemy import select

# Add backend directory to sys.path
backend_path = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.append(backend_path)

try:
    from src.db.session import async_session_maker
    from src.db.models import User, Organization
    from src.core.security import get_password_hash
except ImportError as e:
    print(f"ImportError: {e}")
    sys.exit(1)

async def create_admin():
    async with async_session_maker() as db:
        try:
            # 1. Ensure Organization exists
            org_slug = "default-org"
            result = await db.execute(select(Organization).where(Organization.slug == org_slug))
            org = result.scalar_one_or_none()
            
            if not org:
                print(f"Creating default organization: {org_slug}")
                org = Organization(
                    name="Default Organization",
                    slug=org_slug,
                    is_active=True
                )
                db.add(org)
                await db.commit()
                await db.refresh(org)
            else:
                print(f"Using existing organization: {org_slug} ({org.id})")

            # 2. Upsert User
            email = "admin@example.com"
            password = "password"
            hashed_pw = get_password_hash(password)
            
            result = await db.execute(select(User).where(User.email == email))
            user = result.scalar_one_or_none()
            
            if not user:
                print(f"Creating admin user: {email}")
                user = User(
                    email=email,
                    hashed_password=hashed_pw,
                    role="admin",
                    organization_id=org.id,
                    is_active=True
                )
                db.add(user)
            else:
                print(f"Updating admin user password: {email}")
                user.hashed_password = hashed_pw
                user.role = "admin"
                user.organization_id = org.id
                user.is_active = True
                
            await db.commit()
            print("Admin user created/updated successfully.")
            
        except Exception as e:
            print(f"Error creating admin user: {e}")
            await db.rollback()

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(create_admin())
