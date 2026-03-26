
import asyncio
import sys
import os
sys.path.append(os.getcwd())

from src.db.session import engine
from sqlalchemy import inspect

async def get_tables():
    async with engine.connect() as conn:
        def sync_inspect(sync_conn):
            return inspect(sync_conn).get_table_names()
        tables = await conn.run_sync(sync_inspect)
        print(f"Tables: {tables}")

if __name__ == "__main__":
    asyncio.run(get_tables())
