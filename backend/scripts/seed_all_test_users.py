"""全テストユーザー作成スクリプト（SQL直接実行版）"""
import asyncio
import os
from uuid import uuid4
from passlib.context import CryptContext
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@localhost:5432/formwork"
).replace("postgresql://", "postgresql+asyncpg://")

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

USERS = [
    ("admin@example.com", "password", "owner", "Admin User"),
    ("test@example.com", "password123", "member", "Test User"),
]

async def create_users():
    engine = create_async_engine(DATABASE_URL)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with async_session() as db:
        try:
            # Ensure org exists
            result = await db.execute(text("SELECT id FROM organizations LIMIT 1"))
            org_id = result.scalar()

            if not org_id:
                org_id = uuid4()
                await db.execute(text("""
                    INSERT INTO organizations (id, name, slug)
                    VALUES (:id, 'Default Org', 'default-org')
                """), {"id": org_id})
                print(f"Created organization: {org_id}")

            for email, password, role, full_name in USERS:
                result = await db.execute(
                    text("SELECT id FROM users WHERE email = :email"),
                    {"email": email}
                )
                user_id = result.scalar()

                hashed = pwd_context.hash(password)

                if not user_id:
                    user_id = uuid4()
                    await db.execute(text("""
                        INSERT INTO users (id, organization_id, email, hashed_password, role, full_name)
                        VALUES (:id, :org_id, :email, :hashed, :role, :full_name)
                    """), {
                        "id": user_id, "org_id": org_id, "email": email,
                        "hashed": hashed, "role": role, "full_name": full_name
                    })
                    print(f"Created: {email} / {password}")
                else:
                    await db.execute(text("""
                        UPDATE users SET hashed_password = :hashed WHERE id = :id
                    """), {"id": user_id, "hashed": hashed})
                    print(f"Updated password: {email}")

            await db.commit()
            print("All users seeded!")
        except Exception as e:
            print(f"Error: {e}")

if __name__ == "__main__":
    asyncio.run(create_users())
