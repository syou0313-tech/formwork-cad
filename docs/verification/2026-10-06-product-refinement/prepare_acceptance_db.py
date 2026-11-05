"""Create only the empty baseline-reading schema in the disposable audit DB.

The pytest fixtures use a different database and may drop their own tables.
No real project, baseline CSV, credentials, or development DB is used here.
"""
import asyncio

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from src.db.models import Base


async def main() -> None:
    engine = create_async_engine(
        "postgresql+asyncpg://postgres@auditdb:5432/formwork_acceptance_20261006"
    )
    try:
        async with engine.begin() as connection:
            name = (await connection.execute(text("SELECT current_database()"))).scalar_one()
            if name != "formwork_acceptance_20261006":
                raise RuntimeError("Disposable acceptance DB guard failed")
            await connection.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
            await connection.execute(text("CREATE EXTENSION IF NOT EXISTS postgis_sfcgal"))
            await connection.run_sync(Base.metadata.create_all)
            count = (await connection.execute(text("SELECT count(*) FROM projects"))).scalar_one()
            if count:
                raise RuntimeError("The baseline-reading database must remain empty")
            print("Disposable baseline schema ready; projects=0; fixtures use a separate DB")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
