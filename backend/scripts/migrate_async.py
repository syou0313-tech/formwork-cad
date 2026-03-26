import asyncio
import sys
import os
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

sys.path.append(os.path.join(os.path.dirname(__file__), ".."))
from src.config import settings

async def main():
    print("=== Migrating DB for Async Architecture ===")
    
    # Override with asyncpg
    DATABASE_URL = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(DATABASE_URL, echo=True)

    async with engine.begin() as conn:
        print("Creating background_tasks table...")
        await conn.execute(text("""
            CREATE TYPE taskstatus AS ENUM ('PENDING', 'RUNNING', 'COMPLETED', 'FAILED');
        """))
        await conn.execute(text("""
            CREATE TABLE IF NOT EXISTS background_tasks (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                name VARCHAR NOT NULL,
                status taskstatus NOT NULL DEFAULT 'PENDING',
                result JSONB,
                error VARCHAR,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
            );
        """))
        print("Done.")

    await engine.dispose()

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as e:
        # Ignore if type already exists
        if "already exists" in str(e):
            print("Type or table already exists. Skipping.")
        else:
            print(f"Error: {e}")
