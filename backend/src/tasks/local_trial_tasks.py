"""No automatic retry. The durable trial ledger guards duplicate Celery delivery."""
import asyncio
from uuid import UUID
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from src.celery_app import celery_app
from src.config import settings
from src.services.local_trial_workflow import execute_preparation


@celery_app.task(name="local_trial.execute", autoretry_for=(), max_retries=0,
                 soft_time_limit=3500, time_limit=3600, ignore_result=True)
def execute_local_trial(trial_id: str):
    async def run():
        engine = create_async_engine(settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://"),
                                     echo=False, pool_size=2, max_overflow=0)
        try:
            await execute_preparation(async_sessionmaker(engine, expire_on_commit=False), UUID(trial_id))
        finally:
            await engine.dispose()
    asyncio.run(run())
