import asyncio
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy import text

DATABASE_URL = "postgresql+asyncpg://postgres:postgres@localhost:5432/formwork"

async def main():
    engine = create_async_engine(DATABASE_URL)
    async with engine.connect() as conn:
        r = await conn.execute(text("SELECT id FROM projects LIMIT 1"))
        pid = r.scalar()
        print(pid)

if __name__ == "__main__":
    asyncio.run(main())
