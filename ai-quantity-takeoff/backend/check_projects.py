
import asyncio
from sqlalchemy import text
from app.db.database import async_session_maker

async def check_projects():
    async with async_session_maker() as db:
        print("Checking PROJECTS table:")
        result = await db.execute(text("SELECT id, name, status FROM projects"))
        rows = result.all()
        if not rows:
            print("  (No projects found)")
        for row in rows:
            print(f"  ID: {row[0]} | Name: {row[1]} | Status: {row[2]}")

if __name__ == "__main__":
    asyncio.run(check_projects())
