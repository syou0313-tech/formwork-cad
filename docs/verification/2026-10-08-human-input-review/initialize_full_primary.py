import asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from src.db.models import Base
async def main():
    engine = create_async_engine("postgresql+asyncpg://postgres@formwork-input-review-db:5432/formwork_full")
    async with engine.begin() as conn:
        assert (await conn.execute(text("SELECT current_database()"))).scalar_one() == "formwork_full"
        await conn.run_sync(Base.metadata.create_all)
        assert (await conn.execute(text("SELECT count(*) FROM projects"))).scalar_one() == 0
    await engine.dispose()
    print("Isolated empty primary schema initialized; projects=0")
asyncio.run(main())