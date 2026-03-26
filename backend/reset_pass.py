
import asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

from src.db.models import User
from src.config import settings
from src.core.security import get_password_hash

async def main():
    db_url = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(db_url, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with async_session() as db:
        result = await db.execute(select(User).where(User.email == "admin@example.com"))
        user = result.scalar_one_or_none()
        
        if user:
            print(f"Resetting password for {user.email}...")
            user.hashed_password = get_password_hash("password")
            await db.commit()
            print("Password reset to 'password'")
        else:
            print("User not found.")

if __name__ == "__main__":
    asyncio.run(main())
