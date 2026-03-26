
import asyncio
from sqlalchemy import text
from src.db.session import engine

async def migrate():
    async with engine.begin() as conn:
        print("Creating 'snapshots' table...")
        
        query = """
        CREATE TABLE IF NOT EXISTS snapshots (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            project_id UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            name VARCHAR NOT NULL,
            description VARCHAR,
            data JSONB NOT NULL,
            created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now()
        );
        """
        
        try:
            await conn.execute(text(query))
            print("- Table 'snapshots' created (or already exists)")
        except Exception as e:
            print(f"- Error creating table: {e}")
            
    print("Migration completed.")

if __name__ == "__main__":
    asyncio.run(migrate())
