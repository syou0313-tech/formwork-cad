"""Normal calculation progress reaches the DB read by the task API."""
import asyncio
from unittest.mock import AsyncMock,patch
from uuid import uuid4
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker,create_async_engine
from src.config import settings
from src.db.models import BackgroundTask,Project,TaskStatus
from src.services.progress_service import ProgressService
from src.tasks.calculation_tasks import calculate_project_geometries

async def test_geometry_progress_is_visible_before_a_and_never_finishes_early(async_db_session,async_db_engine):
    pid,tid=uuid4(),uuid4()
    async_db_session.add_all([Project(id=pid,name='progress verification'),
        BackgroundTask(id=tid,name='calculation',status=TaskStatus.PENDING,result={'progress':0,'celery_task_id':'keep-me'})])
    await async_db_session.commit()
    url=async_db_engine.url.render_as_string(hide_password=False)
    observed=[]
    async def inspect():
        engine=create_async_engine(url)
        try:
            async with async_sessionmaker(engine)() as db:
                row=(await db.execute(select(BackgroundTask.status,BackgroundTask.result).where(BackgroundTask.id==tid))).one()
                observed.append((row.status,dict(row.result)))
        finally:await engine.dispose()
    async def geometry(*args,**kwargs):
        await ProgressService.update_progress(kwargs['task_id'],percent=40,phase='DIFF',message='geometry in progress')
        await inspect()
        await ProgressService.complete_task(kwargs['task_id'])
        await inspect()
        return {'skipped':True,'mode':'optimized','execution_time_ms':1,'cache_ineligible_count':0}
    async def estimation(*args,**kwargs):
        await inspect()
        return {'summary':{'total_formwork':0},'results':[]}
    with (patch.object(settings,'DATABASE_URL',url),
          patch.object(calculate_project_geometries,'update_state'),
          patch.object(ProgressService,'_get_redis',AsyncMock(return_value=None)),
          patch('src.services.spatial_calculation_service_v2.SpatialCalculationServiceV2.run_optimized_pipeline',side_effect=geometry),
          patch('src.services.estimation_service.EstimationService.calculate_project',side_effect=estimation)):
        await asyncio.to_thread(calculate_project_geometries.run,str(pid),False,str(tid))
    assert [item[1]['progress'] for item in observed]==[40,95,97]
    assert all(status==TaskStatus.RUNNING for status,_ in observed)
    assert all(item['celery_task_id']=='keep-me' for _,item in observed)
    assert observed[1][1]['phase']=='GEOMETRY_COMPLETE'
    assert observed[2][1]['phase']=='ESTIMATION'


def test_redis_progress_survives_separate_worker_event_loops(monkeypatch):
    import redis.asyncio as redis
    import src.services.progress_service as module
    # The same worker starts a fresh asyncio loop for each task.
    store={}; clients=[]
    class LoopOwnedRedis:
        def __init__(self):self.loop=None;self.closed=False;clients.append(self)
        async def ping(self):self.loop=asyncio.get_running_loop()
        def check(self):assert self.loop is asyncio.get_running_loop(),'client used from another loop'
        async def get(self,key):self.check();return store.get(key)
        async def set(self,key,value,**kwargs):self.check();store[key]=value
        async def delete(self,key):self.check();store.pop(key,None)
        async def aclose(self):self.check();self.closed=True
    monkeypatch.setattr(redis,'from_url',lambda *a,**k:LoopOwnedRedis())
    if hasattr(module,'_redis_client'):monkeypatch.setattr(module,'_redis_client',None)
    monkeypatch.setattr(ProgressService,'_memory_store',{})
    async def write():await ProgressService.update_progress('two-loops',percent=37,phase='DIFF')
    async def read():assert (await ProgressService.get_progress('two-loops')).percent==37
    asyncio.run(write());asyncio.run(read())
    assert clients and all(client.closed for client in clients)


async def test_cancelled_redis_ping_closes_its_client(monkeypatch):
    import redis.asyncio as redis
    closed = []
    class CancelledRedis:
        async def ping(self): raise asyncio.CancelledError()
        async def aclose(self): closed.append(True)
    monkeypatch.setattr(redis, "from_url", lambda *a, **k: CancelledRedis())
    with pytest.raises(asyncio.CancelledError):
        await ProgressService._get_redis()
    assert closed == [True]
