"""Adminユーザー作成スクリプト（SQL直接実行版）"""
import asyncio
import os
from uuid import uuid4
from passlib.context import CryptContext
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

# Local execution uses localhost
DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@localhost:5432/formwork"
).replace("postgresql://", "postgresql+asyncpg://")

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

async def create_admin_user():
    engine = create_async_engine(DATABASE_URL)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with async_session() as db:
        try:
            # Check if org exists
            result = await db.execute(text("SELECT id FROM organizations LIMIT 1"))
            org_id = result.scalar()

            if not org_id:
                org_id = uuid4()
                await db.execute(text("""
                    INSERT INTO organizations (id, name, slug)
                    VALUES (:id, 'Default Org', 'default-org')
                """), {"id": org_id})
                print(f"Created organization: {org_id}")

            # Check if user exists
            result = await db.execute(
                text("SELECT id FROM users WHERE email = :email"),
                {"email": "admin@example.com"}
            )
            user_id = result.scalar()

            if not user_id:
                user_id = uuid4()
                hashed = pwd_context.hash("password123")
                await db.execute(text("""
                    INSERT INTO users (id, organization_id, email, hashed_password, role, full_name)
                    VALUES (:id, :org_id, 'admin@example.com', :hashed, 'owner', 'System Admin')
                """), {"id": user_id, "org_id": org_id, "hashed": hashed})
                print(f"Created user: admin@example.com / password123")
            else:
                # Update password just in case
                hashed = pwd_context.hash("password123")
                await db.execute(text("""
                    UPDATE users SET hashed_password = :hashed WHERE id = :id
                """), {"id": user_id, "hashed": hashed})
                print("Admin user already exists. Password updated.")

            await db.commit()
            print("Done!")
        except Exception as e:
            print(f"Error during seeding: {e}")
            # If table doesn't exist, we might need to verify schema
            if "does not exist" in str(e):
                print("Tables do not exist. Please run migration or create_tables check.")

if __name__ == "__main__":
    asyncio.run(create_admin_user())
