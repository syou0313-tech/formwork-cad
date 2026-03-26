import asyncio
import sys
import os
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

sys.path.append(os.path.join(os.path.dirname(__file__), ".."))
from src.config import settings

async def main():
    table_name = sys.argv[1] if len(sys.argv) > 1 else "openings"
    print(f"=== Checking table: {table_name} ===")
    
    # Override with asyncpg
    DATABASE_URL = "postgresql+asyncpg://postgres:postgres@localhost:5432/formwork_db"
    engine = create_async_engine(DATABASE_URL, echo=False)

    async with engine.connect() as conn:
        # Check existence
        result = await conn.execute(text(f"SELECT to_regclass('public.{table_name}')"))
        exists = result.scalar()
        print(f"Table '{table_name}' exists: {exists}")
        
        if exists:
             cols = await conn.execute(text(f"SELECT column_name, data_type FROM information_schema.columns WHERE table_name = '{table_name}'"))
             print("Columns:")
             for c in cols:
                 print(f" - {c[0]}: {c[1]}")

    await engine.dispose()

if __name__ == "__main__":
    asyncio.run(main())
