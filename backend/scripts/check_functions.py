
import asyncio
import os
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy import text
from src.config import settings

async def check_funcs():
    db_url = settings.DATABASE_URL
    if db_url.startswith("postgresql://"):
        db_url = db_url.replace("postgresql://", "postgresql+asyncpg://")
    
    engine = create_async_engine(db_url)
    async with engine.connect() as conn:
        result = await conn.execute(text("SELECT pronamespace::regnamespace, proname, pg_get_function_arguments(oid) FROM pg_proc WHERE proname LIKE 'st_%area%'"))
        print("Available functions:")
        for row in result:
            print(f"{row[0]}.{row[1]} ({row[2]})")
            
        print("-" * 20)
        result = await conn.execute(text("SELECT pronamespace::regnamespace, proname, pg_get_function_arguments(oid) FROM pg_proc WHERE proname LIKE 'st_%volume%'"))
        print("Available volume functions:")
        for row in result:
            print(f"{row[0]}.{row[1]} ({row[2]})")

if __name__ == "__main__":
    if not os.path.exists("backend"):
        os.chdir("c:/Users/syou/.gemini/antigravity/scratch/formwork-cad")
    import sys
    sys.path.append(os.getcwd() + "/backend")
    asyncio.run(check_funcs())
