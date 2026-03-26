import asyncio
import os
from sqlalchemy import text, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker
from src.db.models import User
from src.core.security import verify_password, get_password_hash
import sys

# DATABASE_URL adjustment for script
DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@db:5432/formwork"
).replace("postgresql://", "postgresql+asyncpg://")

async def debug_login():
    engine = create_async_engine(DATABASE_URL)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    print("--- DEBUG START ---")
    async with async_session() as db:
        # 1. Fetch User
        result = await db.execute(select(User).where(User.email == 'test@example.com'))
        user = result.scalar_one_or_none()

        if not user:
            print("ERROR: User 'test@example.com' not found!")
            return

        print(f"User found: {user.email}")
        print(f"Stored Hash: {user.hashed_password}")
        print(f"Is Active: {user.is_active}")

        # 2. Verify Password
        password = "password123"
        is_valid = verify_password(password, user.hashed_password)
        print(f"Verify 'password123': {is_valid}")

        if not is_valid:
            print("Mismatch! Generating new hash and updating...")
            new_hash = get_password_hash(password)
            print(f"New Hash: {new_hash}")
            
            # Verify the new hash immediately
            check_new = verify_password(password, new_hash)
            print(f"Verify New Hash: {check_new}")

            if check_new:
                user.hashed_password = new_hash
                await db.commit()
                print("UPDATE SUCCESS: Database updated with new hash.")
            else:
                print("CRITICAL: Newly generated hash failed verification!")
        else:
            print("SUCCESS: Password matches stored hash.")

    print("--- DEBUG END ---")

if __name__ == "__main__":
    asyncio.run(debug_login())
