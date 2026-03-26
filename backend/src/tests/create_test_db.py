
import asyncio
import asyncpg
from src.config import settings

async def create_database():
    # Connect to default 'postgres' database to create new db
    # Parse existing URL to replace dbname
    base_url = settings.DATABASE_URL.rsplit('/', 1)[0] + "/postgres"
    db_name = settings.DATABASE_URL.rsplit('/', 1)[1]
    
    print(f"Connecting to {base_url} to create {db_name}...")
    
    try:
        conn = await asyncpg.connect(base_url)
        # Check if exists
        exists = await conn.fetchval("SELECT 1 FROM pg_database WHERE datname=$1", db_name)
        if not exists:
            print(f"Creating database {db_name}...")
            await conn.execute(f'CREATE DATABASE "{db_name}"')
            print("Database created.")
        else:
            print(f"Database {db_name} already exists.")
        await conn.close()
    except Exception as e:
        print(f"Error creating database: {e}")

if __name__ == "__main__":
    asyncio.run(create_database())
