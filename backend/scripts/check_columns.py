
import asyncio
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy import text, inspect

DATABASE_URL = "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/formwork"

async def check_columns():
    engine = create_async_engine(DATABASE_URL)
    async with engine.connect() as conn:
        # inspect is synchronous, need run_sync
        def get_columns(connection):
            inspector = inspect(connection)
            return [c['name'] for c in inspector.get_columns('members')]
        
        columns = await conn.run_sync(get_columns)
        print(f"Members columns: {columns}")
        print(f"grid_id in columns: {'grid_id' in columns}")
        print(f"grid_id_x in columns: {'grid_id_x' in columns}")

if __name__ == "__main__":
    asyncio.run(check_columns())
