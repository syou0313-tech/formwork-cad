
import asyncio
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy import text

# Hardcoded from config.py
DATABASE_URL = "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/formwork"

async def check_tables():
    engine = create_async_engine(DATABASE_URL)
    async with engine.connect() as conn:
        print("Checking tables...")
        for table in ['calculation_reasons', 'rebars', 'grids']:
            result = await conn.execute(text(f"SELECT to_regclass('public.{table}');"))
            exists = result.scalar()
            print(f"{table} exists: {exists is not None}")

if __name__ == "__main__":
    asyncio.run(check_tables())
