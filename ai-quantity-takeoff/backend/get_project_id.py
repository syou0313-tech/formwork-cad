
import asyncio
from sqlalchemy import text
from app.db.database import async_session_maker

async def main():
    try:
        async with async_session_maker() as session:
            result = await session.execute(text("SELECT id FROM projects LIMIT 1"))
            project_id = result.scalar()
            print(str(project_id) if project_id else "NO_PROJECT")
    except Exception as e:
        print(f"ERROR: {e}")

if __name__ == "__main__":
    asyncio.run(main())
