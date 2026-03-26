
import asyncio
import os
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

DB_URL = os.getenv("DATABASE_URL", "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/formwork")

async def verify():
    engine = create_async_engine(DB_URL)
    async with engine.connect() as conn:
        # Test if ST_MakePoint in VALUES works with Z
        sql = text("""
            WITH pts AS (
                VALUES (1, ST_MakePoint(1, 1, 0.25))
            )
            SELECT ST_AsText(column2) as pt, ST_Z(column2) as z FROM pts
        """)
        result = await conn.execute(sql)
        row = result.fetchone()
        print(f"PT: {row.pt}")
        print(f"Z: {row.z}")

    await engine.dispose()

if __name__ == "__main__":
    if os.name == 'nt':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(verify())
