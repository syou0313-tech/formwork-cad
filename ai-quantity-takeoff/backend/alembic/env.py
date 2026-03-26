"""
Alembic非同期マイグレーション環境
PostGIS空間型の変更検知とgeoalchemy2インポートの強制
"""

import asyncio
from logging.config import fileConfig

from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from alembic import context

# プロジェクトのモデルをインポート
from app.db.database import Base
from app.models import spatial  # 空間データモデル

# Alembic Config オブジェクト
config = context.config

# ロギング設定
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# メタデータ（全テーブル定義）
target_metadata = Base.metadata


def include_object(object, name, type_, reflected, compare_to):
    """
    PostGISのシステムテーブルをマイグレーション対象から除外する
    
    罠②対策: AlembicがPostGISのシステムテーブルを「消去対象」として
    認識しないようにする
    """
    if type_ == "table" and name in [
        "spatial_ref_sys",      # PostGISの空間参照系テーブル
        "geometry_columns",     # PostGISのジオメトリカラム情報
        "geography_columns",    # PostGISの地理カラム情報
        "spatialite_history",   # SpatiaLiteの履歴テーブル
    ]:
        return False
    return True


def run_migrations_offline() -> None:
    """
    オフラインモード: SQLファイルを生成するのみ
    """
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,  # 空間型の変更検知を有効化
        include_object=include_object,  # PostGISシステムテーブルを除外
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    """
    マイグレーション実行（同期ブリッジ）
    """
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,  # 空間型の変更検知を有効化
        include_object=include_object,  # PostGISシステムテーブルを除外
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """
    非同期モード: asyncpgを使用した実際のマイグレーション実行
    """
    # DATABASE_URLを環境変数から取得
    import os
    database_url = os.getenv(
        "DATABASE_URL",
        "postgresql+asyncpg://postgres:postgres@db:5432/formwork_db"
    )
    
    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = database_url

    connectable = async_engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        # 非同期→同期ブリッジ
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    """
    オンラインモード: 非同期マイグレーションを実行
    """
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
