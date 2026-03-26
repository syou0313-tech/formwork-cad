
import asyncio
import asyncpg
from src.config import settings

async def enable_postgis():
    print("Enabling PostGIS extensions...")
    try:
        conn = await asyncpg.connect(settings.DATABASE_URL)
        await conn.execute('CREATE EXTENSION IF NOT EXISTS postgis CASCADE;')
        await conn.execute('CREATE EXTENSION IF NOT EXISTS postgis_sfcgal CASCADE;')
        print("PostGIS and SFCGAL enabled.")
        await conn.close()
    except Exception as e:
        print(f"Error enabling PostGIS: {e}")

if __name__ == "__main__":
    asyncio.run(enable_postgis())
