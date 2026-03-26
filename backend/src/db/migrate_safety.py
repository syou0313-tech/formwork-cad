
import asyncio
from sqlalchemy import text
from src.db.session import engine

async def migrate():
    async with engine.begin() as conn:
        print("Checking safety columns in 'members' table...")
        
        # Add is_confirmed
        try:
            await conn.execute(text("ALTER TABLE members ADD COLUMN IF NOT EXISTS is_confirmed BOOLEAN DEFAULT FALSE"))
            print("- Processed is_confirmed")
        except Exception as e:
            print(f"- Warning: Could not add is_confirmed. {e}")

        # Add is_locked
        try:
            await conn.execute(text("ALTER TABLE members ADD COLUMN IF NOT EXISTS is_locked BOOLEAN DEFAULT FALSE"))
            print("- Processed is_locked")
        except Exception as e:
            print(f"- Warning: Could not add is_locked. {e}")

        # Add is_deleted
        try:
            await conn.execute(text("ALTER TABLE members ADD COLUMN IF NOT EXISTS is_deleted BOOLEAN DEFAULT FALSE"))
            print("- Processed is_deleted")
        except Exception as e:
            print(f"- Warning: Could not add is_deleted. {e}")
            
    print("Migration completed.")

if __name__ == "__main__":
    asyncio.run(migrate())
