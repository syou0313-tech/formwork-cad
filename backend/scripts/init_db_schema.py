"""
DBスキーマ初期化スクリプト
既存のテーブルをDROPし、最新のモデル定義（Grid含む）で再作成する。
"""
import asyncio
import os
import sys

# パス解決
sys.path.append(os.getcwd())

from src.db.session import engine
from src.db.models import Base

async def init_db():
    print("🔄 Initializing Database Schema...")
    try:
        async with engine.begin() as conn:
            # 外部キー制約があるため、DROPは慎重に行うか、cascadeを使う
            # ここではシンプルに drop_all / create_all を使用
            print("  - Dropping all tables...")
            await conn.run_sync(Base.metadata.drop_all)
            print("  - Creating all tables...")
            await conn.run_sync(Base.metadata.create_all)
        print("✅ Database Schema Initialized Successfully.")
    except Exception as e:
        print(f"❌ Error initializing DB: {e}")
        raise

if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(init_db())
