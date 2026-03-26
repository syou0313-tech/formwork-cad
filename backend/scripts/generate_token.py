
import asyncio
import sys
import os
import uuid
import logging
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy import select

# Setup path
sys.path.append(os.getcwd())
sys.path.append(os.path.join(os.getcwd(), "backend"))

from src.db.models import User
from src.config import settings
from src.core.security import create_access_token

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("TokenGen")

async def generate():
    db_url = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(db_url, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with async_session() as db:
        stmt = select(User).where(User.email == "admin@example.com")
        res = await db.execute(stmt)
        user = res.scalar_one_or_none()

        if user:
            token = create_access_token(user.id, user.organization_id, "admin")
            print(f"TOKEN:{token}")
        else:
            logger.error("User not found")

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(generate())
