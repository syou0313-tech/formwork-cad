import asyncio
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy import text

DATABASE_URL = "postgresql+asyncpg://postgres:postgres@localhost:5432/formwork"

async def migrate():
    engine = create_async_engine(DATABASE_URL)
    async with engine.begin() as conn:
        print("Adding formwork_area_sfcgal column...")
        try:
            await conn.execute(text("ALTER TABLE members ADD COLUMN IF NOT EXISTS formwork_area_sfcgal FLOAT"))
            print("Column added.")
        except Exception as e:
            print(f"Error: {e}")
            
if __name__ == "__main__":
    asyncio.run(migrate())
