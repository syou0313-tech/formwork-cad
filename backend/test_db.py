import asyncio
import os
import sys

# Add src to path
sys.path.append(os.getcwd())

from sqlalchemy.ext.asyncio import create_async_engine
from src.config import settings

async def main():
    print("Testing DB Connection...")
    url = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    print(f"URL: {url}")
    
    try:
        engine = create_async_engine(url)
        async with engine.connect() as conn:
            print("Successfully connected!")
            
        await engine.dispose()
    except Exception as e:
        print(f"Connection failed: {e}")
        import traceback
        traceback.print_exc()

if __name__ == '__main__':
    asyncio.run(main())
