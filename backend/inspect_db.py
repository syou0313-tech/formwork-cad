
import asyncio
import sys
import os
sys.path.append(os.getcwd())

from src.db.session import async_session_maker
from sqlalchemy import text

async def inspect():
    async with async_session_maker() as db:
        res = await db.execute(text("SELECT column_name FROM information_schema.columns WHERE table_name = 'members'"))
        cols = [r[0] for r in res]
        print(f"Columns in 'members': {cols}")

if __name__ == "__main__":
    asyncio.run(inspect())
