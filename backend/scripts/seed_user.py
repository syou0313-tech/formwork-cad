"""テストユーザー作成スクリプト"""
import asyncio
import os
from uuid import uuid4

from passlib.context import CryptContext
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@db:5432/formwork"
).replace("postgresql://", "postgresql+asyncpg://")

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


async def create_test_user():
    engine = create_async_engine(DATABASE_URL)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with async_session() as db:
        # Check if org exists
        result = await db.execute(text("SELECT id FROM organizations LIMIT 1"))
        org_id = result.scalar()

        if not org_id:
            org_id = uuid4()
            await db.execute(text("""
                INSERT INTO organizations (id, name, slug)
                VALUES (:id, 'Demo Org', 'demo-org')
            """), {"id": org_id})
            print(f"Created organization: {org_id}")

        # Check if user exists
        result = await db.execute(
            text("SELECT id FROM users WHERE email = :email"),
            {"email": "test@example.com"}
        )
        user_id = result.scalar()

        if not user_id:
            user_id = uuid4()
            hashed = pwd_context.hash("password123")
            await db.execute(text("""
                INSERT INTO users (id, organization_id, email, hashed_password, role, full_name)
                VALUES (:id, :org_id, 'test@example.com', :hashed, 'admin', 'Test User')
            """), {"id": user_id, "org_id": org_id, "hashed": hashed})
            print(f"Created user: test@example.com / password123")
        else:
            print("User already exists")

        await db.commit()
        print("Done!")


if __name__ == "__main__":
    asyncio.run(create_test_user())
