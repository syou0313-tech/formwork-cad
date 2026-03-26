
import asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

from src.db.models import User
from src.config import settings

async def main():
    db_url = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(db_url, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with async_session() as db:
        result = await db.execute(select(User))
        users = result.scalars().all()
        
        print("\n--- Users in Database ---")
        for user in users:
            print(f"Email: {user.email}, Role: {user.role}, Name: {user.full_name}")
            # Note: We cannot retrieve the password from the hash. 
            # If you don't know the password, we might need to reset it.
            
if __name__ == "__main__":
    asyncio.run(main())
