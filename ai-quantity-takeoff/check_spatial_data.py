import asyncio
import os
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy import text

# 環境変数からDB接続情報を取得、なければデフォルト
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql+asyncpg://postgres:postgres@localhost:5432/ai_estimation_db")

# Docker内部用のアドレスに書き換え（必要であれば）
# DATABASE_URL = DATABASE_URL.replace("localhost", "ai_estimator_db")

async def check_data():
    engine = create_async_engine(DATABASE_URL, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with async_session() as session:
        print(f"Checking data for Project: 00000000-0000-0000-0000-000000000001")
        
        tables = ["spatial_columns", "spatial_beams", "spatial_walls", "spatial_slabs"]
        total_count = 0
        
        for table in tables:
            try:
                query = text(f"SELECT COUNT(*) FROM {table} WHERE project_id = '00000000-0000-0000-0000-000000000001'")
                result = await session.execute(query)
                count = result.scalar()
                print(f"Table {table}: {count} records")
                total_count += count
                
                if count > 0:
                    # サンプルデータの source_page を確認
                    sample_query = text(f"SELECT source_page FROM {table} WHERE project_id = '00000000-0000-0000-0000-000000000001' LIMIT 1")
                    sample = await session.execute(sample_query)
                    page = sample.scalar()
                    print(f"  - Sample source_page: {page}")
                    
            except Exception as e:
                print(f"Error checking {table}: {e}")

        print(f"Total objects: {total_count}")
        
    await engine.dispose()

if __name__ == "__main__":
    # Windows/Docker環境の違いを吸収
    try:
        asyncio.run(check_data())
    except RuntimeError:
        loop = asyncio.get_event_loop()
        loop.run_until_complete(check_data())
