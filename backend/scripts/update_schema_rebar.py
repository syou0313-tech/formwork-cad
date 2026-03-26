import asyncio
import os
import sys
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from src.config import settings

# 設定読み込み
# verify_optimization.py と同様のロジックで asyncpg 用の URL を生成
DATABASE_URL = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://") if "asyncpg" not in settings.DATABASE_URL else settings.DATABASE_URL

async def update_schema():
    print(f"Connecting to database...")
    engine = create_async_engine(DATABASE_URL, echo=True)
    
    async with engine.begin() as conn:
        try:
            print("Checking existence of rebar_size column...")
            # カラムが存在するか確認
            result = await conn.execute(text("""
                SELECT column_name 
                FROM information_schema.columns 
                WHERE table_name='members' AND column_name='rebar_size';
            """))
            exists = result.scalar()
            
            if not exists:
                print("Adding rebar_size column to members table...")
                await conn.execute(text("""
                    ALTER TABLE members 
                    ADD COLUMN rebar_size VARCHAR(10) DEFAULT 'D10';
                """))
                print("Column added successfully.")
            else:
                print("Column rebar_size already exists.")
                
        except Exception as e:
            print(f"Error updating schema: {e}")
            raise
    
    await engine.dispose()

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(update_schema())
