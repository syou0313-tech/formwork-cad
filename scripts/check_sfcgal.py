import asyncio
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy import text
import os

# Use localhost for verified connection
DATABASE_URL = "postgresql+asyncpg://postgres:postgres@localhost:5432/formwork"

async def check_extensions():
    try:
        engine = create_async_engine(DATABASE_URL)
        async with engine.connect() as conn:
            print("Checking for SFCGAL extension...")
            # Check available extensions
            sql = text("SELECT name, default_version, installed_version FROM pg_available_extensions WHERE name LIKE '%sfcgal%'")
            result = await conn.execute(sql)
            rows = result.fetchall()
            
            if not rows:
                print("SFCGAL extension NOT found in pg_available_extensions.")
            else:
                for row in rows:
                    print(f"Name: {row.name}, Default: {row.default_version}, Installed: {row.installed_version}")
                    
            # Try creating it if not installed
            print("\nAttempting to CREATE EXTENSION postgis_sfcgal...")
            try:
                await conn.execute(text("CREATE EXTENSION IF NOT EXISTS postgis_sfcgal"))
                await conn.commit()
                print("SUCCESS: postgis_sfcgal extension enabled.")
            except Exception as e:
                print(f"FAILED to enable extension: {e}")
                
    except Exception as e:
        print(f"Connection Failed: {e}")

if __name__ == "__main__":
    asyncio.run(check_extensions())
