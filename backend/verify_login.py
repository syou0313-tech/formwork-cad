
import asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

from src.db.models import User
from src.config import settings
from src.core.security import verify_password, get_password_hash

async def main():
    db_url = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(db_url, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    target_email = "admin@example.com"
    target_password = "password"

    print(f"Testing login for: {target_email} / {target_password}")

    async with async_session() as db:
        # 1. Fetch User
        result = await db.execute(select(User).where(User.email == target_email))
        user = result.scalar_one_or_none()
        
        if not user:
            print("ERROR: User not found in DB.")
            return

        print(f"User found: {user.email}")
        print(f"Stored Hash (prefix): {user.hashed_password[:10]}...")

        # 2. Verify Password
        is_valid = verify_password(target_password, user.hashed_password)
        print(f"Verify Result: {is_valid}")

        if not is_valid:
            print("--- DEBUG INFO ---")
            new_hash = get_password_hash(target_password)
            print(f"New Hash generated currently: {new_hash}")
            print("If the verification fails, it might be due to bcrypt version mismatch or encoding.")

if __name__ == "__main__":
    asyncio.run(main())
