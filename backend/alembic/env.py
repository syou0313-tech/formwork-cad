import asyncio
import os
import sys
from logging.config import fileConfig

from sqlalchemy import pool, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from alembic import context

# プロジェクトルートをパスに追加
sys.path.append(os.getcwd())

from src.config import settings
from src.db.models import Base

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Interpret the config file for Python logging.
# This line sets up loggers basically.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# add your model's MetaData object here
# for 'autogenerate' support
target_metadata = Base.metadata

# other values from the config, defined by the needs of env.py,
# can be acquired:
# my_important_option = config.get_main_option("my_important_option")
# ... etc.


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    This configures the context with just a URL
    and not an Engine, though an Engine is acceptable
    here as well.  By skipping the Engine creation
    we don't even need a DBAPI to be available.

    Calls to context.execute() here emit the given string to the
    script output.

    """
    url = settings.DATABASE_URL
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def _include_object(object_, name, type_, reflected, compare_to):
    """autogenerate で無視すべきオブジェクトを判定。

    - PostGIS の tiger / topology スキーマに属するテーブル/インデックスは
      拡張側が管理するため、models.py に無くても削除対象にしない
    - spatial_ref_sys, geometry_columns 等 PostGIS 管理テーブルも同様
    """
    # 非 public スキーマのオブジェクトはすべて無視
    schema = getattr(object_, "schema", None)
    if schema and schema != "public":
        return False
    # public 内でも PostGIS 管理テーブルは無視
    if type_ == "table" and name in (
        "spatial_ref_sys",
        "geometry_columns",
        "geography_columns",
        "raster_columns",
        "raster_overviews",
    ):
        return False
    return True


def do_run_migrations(connection: Connection) -> None:
    # PostGIS が search_path に "topology, tiger" を追加するため、
    # Alembic の reflection が tiger/topology スキーマのテーブルを
    # default schema の一部として検出してしまう。
    # 比較対象を public schema に限定するため search_path を強制上書きする。
    connection.execute(text("SET search_path TO public"))

    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        include_schemas=False,
        include_object=_include_object,
        # GeoAlchemy2 の Geometry 型は reflection で属性差分が出やすく、
        # 実質同一なのに false positive を吐くため type 比較は無効化する
        compare_type=False,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """In this scenario we need to create an Engine
    and associate a connection with the context.

    """
    # config.get_section(config.config_ini_section) は ini ファイルの内容を返す
    # sqlalchemy.url を設定で上書きするが、
    # asyncpg を使うために drivername を確認・修正する

    configuration = config.get_section(config.config_ini_section).copy()
    configuration["sqlalchemy.url"] = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")

    connectable = async_engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    # connectable.begin() で外側を async transaction で囲むことで、
    # run_sync 内の alembic transaction が完了時に確実に commit される。
    # 旧版の `async with connectable.connect()` だと alembic 内部の commit が
    # 外側の async connection に反映されず silent rollback する罠がある。
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
        await connection.commit()

    await connectable.dispose()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""

    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
