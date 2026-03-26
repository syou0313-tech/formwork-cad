"""
マイグレーション適用スクリプト
Dockerコンテナ内で実行してnet_geometryカラムを追加
"""
import asyncio
import os
import sys

# プロジェクトルートをパスに追加
sys.path.insert(0, '/app')

from alembic.config import Config
from alembic import command


async def run_migration():
    """Alembicマイグレーションを実行"""
    try:
        # Alembic設定を読み込み
        alembic_cfg = Config("/app/alembic.ini")
        
        # DATABASE_URLを環境変数から取得
        database_url = os.getenv(
            "DATABASE_URL",
            "postgresql+asyncpg://postgres:postgres@db:5432/formwork_db"
        )
        
        print(f"データベースURL: {database_url}")
        print("マイグレーションを実行中...")
        
        # マイグレーションを最新バージョンに適用
        command.upgrade(alembic_cfg, "head")
        
        print("✅ マイグレーション完了")
        
    except Exception as e:
        print(f"❌ マイグレーションエラー: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(run_migration())
