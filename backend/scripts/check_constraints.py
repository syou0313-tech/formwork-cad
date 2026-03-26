
import asyncio
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy import text, inspect

# Hardcoded from config.py
DATABASE_URL = "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/formwork"

async def check_constraints():
    engine = create_async_engine(DATABASE_URL)
    async with engine.connect() as conn:
        def get_fks(connection):
            inspector = inspect(connection)
            fks = inspector.get_foreign_keys('members')
            return fks
        
        fks = await conn.run_sync(get_fks)
        print("Foreign Keys on members:")
        for fk in fks:
            print(f"  Name: {fk['name']}, Constrained Columns: {fk['constrained_columns']}, Referred Table: {fk['referred_table']}")

if __name__ == "__main__":
    asyncio.run(check_constraints())
