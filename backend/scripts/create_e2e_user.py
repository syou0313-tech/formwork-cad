import asyncio
import sys
import os

# Ensure /app is in sys.path so we can import src
sys.path.append('/app')

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

from src.config import settings
from src.core.security import get_password_hash
from src.db.models import User

async def create_e2e_user():
    print("Connecting to DB...")
    db_url = settings.DATABASE_URL
    if db_url.startswith("postgresql://"):
        db_url = db_url.replace("postgresql://", "postgresql+asyncpg://")
    
    engine = create_async_engine(db_url, echo=True)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with async_session() as session:
        email = "test_e2e@example.com"
        password = "password123"
        hashed_pw = get_password_hash(password)

        print(f"Checking for user: {email}")
        result = await session.execute(select(User).where(User.email == email))
        user = result.scalar_one_or_none()

        if user:
            print("User exists. Updating password...")
            user.hashed_password = hashed_pw
            user.is_active = True
        else:
            print("User does not exist. Creating...")
            # Assuming organization_id is required. We'll try to fetch one or create a dummy.
            # For simplicity, we assume an org exists or we pick the first one.
            # If no orgs, we might fail, but let's try assuming 'default' org or similar if models define it.
            # Actually, User model usually has organization_id. Let's check if we can get one.
            from src.db.models import Organization
            org_res = await session.execute(select(Organization))
            org = org_res.scalars().first()
            
            if not org:
                print("No organization found. Creating 'Test Org'...")
                org = Organization(name="Test Org", slug="test-org")
                session.add(org)
                await session.flush() # to get ID
            
            user = User(
                email=email,
                hashed_password=hashed_pw,
                full_name="E2E Test User",
                is_active=True,
                role="admin", # Give admin to pass permission checks
                organization_id=org.id
            )
            session.add(user)

        await session.commit()
        print(f"Successfully configured user: {email} / {password}")

    await engine.dispose()

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(create_e2e_user())
