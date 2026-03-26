import asyncio
from app.db.database import engine
from sqlalchemy import text

async def test_db():
    try:
        async with engine.begin() as conn:
            result = await conn.execute(text('SELECT 1'))
            print('✅ DB Connection Test:', result.scalar())
            return True
    except Exception as e:
        print('❌ DB Connection Failed:', e)
        return False

if __name__ == "__main__":
    success = asyncio.run(test_db())
    exit(0 if success else 1)
