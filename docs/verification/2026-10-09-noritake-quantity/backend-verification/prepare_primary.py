"""Empty primary schema; pytest owns the separate fixture database."""
import asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from src.db.models import Base

async def main():
    engine=create_async_engine('postgresql+asyncpg://postgres@auditdb:5432/formwork_full')
    async with engine.begin() as connection:
        assert (await connection.execute(text('SELECT current_database()'))).scalar_one()=='formwork_full'
        await connection.run_sync(Base.metadata.create_all)
        assert (await connection.execute(text('SELECT count(*) FROM projects'))).scalar_one()==0
    await engine.dispose()
    print('Empty primary schema ready; no project or actual data')

asyncio.run(main())
