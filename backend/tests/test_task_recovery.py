"""処理の強制終了・心拍・回収と、既存APIからの再実行の契約。"""
import asyncio
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
from unittest.mock import patch
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, text, update

from src.config import Settings, settings
from src.db.models import BackgroundTask, Floor, Project, TaskStatus


def _url(engine):
    return engine.url.render_as_string(hide_password=False)


async def _seed(db, org, user, *, status=TaskStatus.RUNNING, age=400, managed=True):
    from src.tasks.task_recovery import _owner
    project = Project(id=uuid4(), organization_id=org.id, created_by=user.id,
                      name="停止回収の試験", settings={"status": "draft"})
    task = BackgroundTask(
        id=uuid4(), organization_id=org.id,
        name=f"Calculate Quantities for Project {project.id}", status=status,
        result={"progress": 47, "celery_task_id": str(uuid4()), "snapshot_id": "keep",
                **({"recovery_guard": 1, "recovery_owner": _owner()} if managed else {})},
        updated_at=datetime.now(timezone.utc) - timedelta(seconds=age),
    )
    db.add_all([project, task])
    await db.commit()
    return project, task


async def _load(db, task_id):
    await db.rollback()
    return (await db.execute(select(BackgroundTask).where(BackgroundTask.id == task_id)
                            .execution_options(populate_existing=True))).scalar_one()


async def test_dead_process_does_not_keep_project_blocked(
    client, async_db_session, async_db_engine, test_organization, test_user, auth_cookies,
):
    project, task = await _seed(async_db_session, test_organization, test_user,
                                status=TaskStatus.PENDING)
    task_id, project_id = task.id, project.id
    env = {**os.environ, "DATABASE_URL": _url(async_db_engine), "TASK_RECORD_ID": str(task_id)}
    code = """
import asyncio, os, time
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from src.config import settings
from src.tasks.calculation_tasks import claim_pending_background_task
async def claim():
    engine = create_async_engine(settings.DATABASE_URL)
    async with async_sessionmaker(engine)() as db:
        assert await claim_pending_background_task(db, os.environ['TASK_RECORD_ID'])
    await engine.dispose()
asyncio.run(claim())
print('claimed', flush=True)
time.sleep(120)
"""
    process = subprocess.Popen([sys.executable, "-c", code], env=env,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        assert await asyncio.wait_for(asyncio.to_thread(process.stdout.readline), 20) == "claimed\n"
        os.kill(process.pid, signal.SIGKILL)
        assert await asyncio.to_thread(process.wait, 10) == -signal.SIGKILL
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)
        process.stdout.close()
        process.stderr.close()

    client.cookies.update(auth_cookies)
    assert (await client.get(f"/api/projects/{project_id}/tasks/active")).json()["tasks"]
    await async_db_session.execute(update(BackgroundTask).where(BackgroundTask.id == task_id)
                                  .values(updated_at=datetime.now(timezone.utc) - timedelta(seconds=400)))
    await async_db_session.commit()

    from src.tasks.task_recovery import recover_stopped_tasks
    assert await asyncio.to_thread(recover_stopped_tasks, _url(async_db_engine)) == 1
    response = await client.get(f"/api/spatial-calc/tasks/{task_id}")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "FAILED"
    assert body["result"]["status"] == "interrupted"
    assert body["result"]["retryable"] is True
    assert body["result"]["data_may_be_partial"] is True
    assert body["result"]["snapshot_id"] == "keep"
    assert body["result"]["progress"] == 47
    assert "中断" in body["result"]["message"]
    assert not (await client.get(f"/api/projects/{project_id}/tasks/active")).json()["tasks"]
    with patch("src.tasks.calculation_tasks.calculate_project_geometries.apply_async") as dispatch:
        retry = await client.post(f"/api/projects/{project_id}/calculation/recalc")
    assert retry.status_code == 202, retry.text
    assert retry.json()["task_id"] != str(task_id)
    dispatch.assert_called_once()
    assert await asyncio.to_thread(recover_stopped_tasks, _url(async_db_engine)) == 0


@pytest.mark.parametrize("status,age,managed,expected", [
    (TaskStatus.RUNNING, 1, True, 0),
    (TaskStatus.PENDING, 90000, False, 0),  # 未配送の受付行はこの回収の対象外
    (TaskStatus.PENDING, 400, True, 1),  # 所有を準備した直後の強制終了
    (TaskStatus.COMPLETED, 90000, True, 0),
    (TaskStatus.FAILED, 90000, True, 0),
    (TaskStatus.RUNNING, 400, False, 0),  # 旧処理は心拍を持たず長時間動き得る
    (TaskStatus.RUNNING, 90000, False, 1),
])
async def test_recovery_preserves_fresh_queued_terminal_and_legacy_live_tasks(
    async_db_session, async_db_engine, test_organization, test_user, status, age, managed, expected,
):
    from src.tasks.task_recovery import recover_stopped_tasks
    _, task = await _seed(async_db_session, test_organization, test_user,
                          status=status, age=age, managed=managed)
    task_id, original = task.id, dict(task.result)
    assert await asyncio.to_thread(recover_stopped_tasks, _url(async_db_engine)) == expected
    stored = await _load(async_db_session, task_id)
    assert stored.status == (TaskStatus.FAILED if expected else status)
    if not expected:
        assert stored.result == original


async def test_live_lock_protects_task_even_when_heartbeat_is_delayed(
    async_db_session, async_db_engine, test_organization, test_user,
):
    from src.tasks.task_recovery import BackgroundTaskLease, recover_stopped_tasks
    from celery.exceptions import Ignore
    _, task = await _seed(async_db_session, test_organization, test_user, status=TaskStatus.PENDING)
    task_id = task.id
    # 心拍を意図的に止める。更新時刻だけを見れば回収される古さでも、所有ロックが優先する。
    with BackgroundTaskLease(task_id, _url(async_db_engine), heartbeat_seconds=1000):
        with pytest.raises(Ignore):
            with BackgroundTaskLease(task_id, _url(async_db_engine)):
                raise AssertionError("重複配送は本体へ入ってはいけない")
        await async_db_session.execute(update(BackgroundTask).where(BackgroundTask.id == task_id)
                                      .values(status=TaskStatus.RUNNING,
                                              updated_at=datetime.now(timezone.utc) - timedelta(days=2)))
        await async_db_session.commit()
        assert await asyncio.to_thread(recover_stopped_tasks, _url(async_db_engine)) == 0
        assert (await _load(async_db_session, task_id)).status == TaskStatus.RUNNING
        await async_db_session.rollback()
    assert await asyncio.to_thread(recover_stopped_tasks, _url(async_db_engine)) == 1


async def test_heartbeat_refreshes_timestamp_without_overwriting_progress(
    async_db_session, async_db_engine, test_organization, test_user,
):
    from src.tasks.task_recovery import BackgroundTaskLease
    _, task = await _seed(async_db_session, test_organization, test_user, status=TaskStatus.PENDING)
    task_id = task.id
    with BackgroundTaskLease(task_id, _url(async_db_engine), heartbeat_seconds=0.05):
        await async_db_session.execute(update(BackgroundTask).where(BackgroundTask.id == task_id)
                                      .values(status=TaskStatus.RUNNING,
                                              updated_at=datetime.now(timezone.utc) - timedelta(days=2)))
        await async_db_session.commit()
        await asyncio.sleep(0.2)
        stored = await _load(async_db_session, task_id)
        assert (datetime.now(timezone.utc) - stored.updated_at).total_seconds() < 2
        assert stored.result["progress"] == 47
        await async_db_session.rollback()


def test_recovery_settings_are_bounded_and_overridable(monkeypatch):
    config = Settings(_env_file=None, DEBUG=True)
    assert config.TASK_RECOVERY_STALE_SECONDS == 300
    assert config.TASK_RECOVERY_INTERVAL_SECONDS == 30
    assert config.TASK_HEARTBEAT_INTERVAL_SECONDS == 30
    assert config.TASK_RECOVERY_STALE_SECONDS <= min(config.IMPORT_TASK_TIME_LIMIT_SECONDS,
                                                    config.CALCULATION_TASK_TIME_LIMIT_SECONDS)
    for changes in ({"TASK_RECOVERY_INTERVAL_SECONDS": 0},
                    {"TASK_HEARTBEAT_INTERVAL_SECONDS": -1},
                    {"TASK_RECOVERY_STALE_SECONDS": 20},
                    {"TASK_RECOVERY_STALE_SECONDS": 90000}):
        with pytest.raises(ValueError):
            Settings(_env_file=None, DEBUG=True, **changes)
    monkeypatch.setenv("TASK_HEARTBEAT_INTERVAL_SECONDS", "10")
    monkeypatch.setenv("TASK_RECOVERY_INTERVAL_SECONDS", "15")
    monkeypatch.setenv("TASK_RECOVERY_STALE_SECONDS", "90")
    custom = Settings(_env_file=None, DEBUG=True)
    assert (custom.TASK_HEARTBEAT_INTERVAL_SECONDS, custom.TASK_RECOVERY_INTERVAL_SECONDS,
            custom.TASK_RECOVERY_STALE_SECONDS) == (10, 15, 90)


@pytest.mark.parametrize("prefix", ["ai-import-", "ai-import-batch-", "ai-classify-", "watch-words-"])
async def test_all_tracked_import_names_are_recovered(
    async_db_session, async_db_engine, test_organization, test_user, prefix,
):
    from src.tasks.task_recovery import recover_stopped_tasks
    project, task = await _seed(async_db_session, test_organization, test_user)
    task.name = f"{prefix}{project.id}"
    # onupdateを発動させず、停止後の時刻を再現する。
    task.updated_at = datetime.now(timezone.utc) - timedelta(seconds=400)
    await async_db_session.commit()
    assert await asyncio.to_thread(recover_stopped_tasks, _url(async_db_engine)) == 1


async def test_concurrent_sweepers_do_not_overwrite_completion_or_other_tasks(
    async_db_session, async_db_engine, test_organization, test_user,
):
    # 別の処理担当は親のfork用Lockを共有しない。その条件でDB側の競合を通す。
    from src.tasks.task_recovery import _recover_stopped_tasks
    _, task = await _seed(async_db_session, test_organization, test_user)
    unrelated = BackgroundTask(name=f"unrelated-{uuid4()}", status=TaskStatus.RUNNING,
                               result={"recovery_guard": 1},
                               updated_at=datetime.now(timezone.utc) - timedelta(days=2))
    async_db_session.add(unrelated)
    await async_db_session.commit()
    task_id, other_id = task.id, unrelated.id
    results = await asyncio.gather(*(
        asyncio.to_thread(_recover_stopped_tasks, _url(async_db_engine)) for _ in range(2)))
    assert sum(results) == 1
    assert (await _load(async_db_session, other_id)).status == TaskStatus.RUNNING
    # 遅い元の仕事の完了・失敗でも中断を消さない。
    from src.tasks.calculation_tasks import complete_running_background_task, fail_active_background_task
    assert not await complete_running_background_task(async_db_session, task_id, {"status": "success"})
    assert not await fail_active_background_task(async_db_session, task_id, "late error")
    assert (await _load(async_db_session, task_id)).result["status"] == "interrupted"


async def test_row_write_contention_does_not_kill_live_worker(
    async_db_session, async_db_engine, test_organization, test_user,
):
    from src.tasks.task_recovery import BackgroundTaskLease, recover_stopped_tasks
    _, task = await _seed(async_db_session, test_organization, test_user, status=TaskStatus.PENDING)
    task_id = task.id
    with patch("src.tasks.task_recovery.os._exit") as exit_process:
        with BackgroundTaskLease(task_id, _url(async_db_engine), heartbeat_seconds=0.05):
            await async_db_session.execute(update(BackgroundTask).where(BackgroundTask.id == task_id)
                                          .values(status=TaskStatus.RUNNING))
            await async_db_session.commit()
            await async_db_session.execute(update(BackgroundTask).where(BackgroundTask.id == task_id)
                                          .values(error="試験用に行ロックを保持"))
            # 心拍の行ロック待ち時間(1秒)を超す。所有ロックは失われていない。
            await asyncio.sleep(1.3)
            exit_process.assert_not_called()
            await async_db_session.commit()
            assert await asyncio.to_thread(recover_stopped_tasks, _url(async_db_engine)) == 0
        exit_process.assert_not_called()


@pytest.mark.parametrize("old_result", [None, ["old evidence"], "old evidence"])
async def test_legacy_non_object_result_is_preserved(
    async_db_session, async_db_engine, test_organization, test_user, old_result,
):
    from src.tasks.task_recovery import recover_stopped_tasks
    _, task = await _seed(async_db_session, test_organization, test_user, age=90000, managed=False)
    task.result = old_result
    task.updated_at = datetime.now(timezone.utc) - timedelta(seconds=90000)
    task_id = task.id
    await async_db_session.commit()
    assert await asyncio.to_thread(recover_stopped_tasks, _url(async_db_engine)) == 1
    recovered = await _load(async_db_session, task_id)
    assert recovered.result["previous_result"] == old_result
    assert recovered.result["status"] == "interrupted"


async def test_completion_in_flight_is_not_overwritten(
    async_db_session, async_db_engine, test_organization, test_user,
):
    from src.tasks.task_recovery import recover_stopped_tasks
    _, task = await _seed(async_db_session, test_organization, test_user)
    task_id = task.id
    await async_db_session.execute(update(BackgroundTask).where(BackgroundTask.id == task_id)
                                  .values(status=TaskStatus.COMPLETED, result={"status": "success"}))
    assert await asyncio.to_thread(recover_stopped_tasks, _url(async_db_engine)) == 0
    await async_db_session.commit()
    assert (await _load(async_db_session, task_id)).status == TaskStatus.COMPLETED


async def test_lost_ownership_connection_stops_the_child_before_recovery(
    async_db_session, async_db_engine, test_organization, test_user,
):
    from src.tasks.task_recovery import _lock_key, recover_stopped_tasks
    _, task = await _seed(async_db_session, test_organization, test_user, status=TaskStatus.PENDING)
    task_id = task.id
    env = {**os.environ, "DATABASE_URL": _url(async_db_engine), "TASK_RECORD_ID": str(task_id)}
    code = '''
import os, sys, time, threading
from src.tasks.task_recovery import BackgroundTaskLease
allow_heartbeat = threading.Event()
heartbeat = BackgroundTaskLease._heartbeat
def delayed_heartbeat(self):
    allow_heartbeat.wait()
    heartbeat(self)
BackgroundTaskLease._heartbeat = delayed_heartbeat
with BackgroundTaskLease(os.environ["TASK_RECORD_ID"], heartbeat_seconds=0.1):
    print("locked", flush=True)
    sys.stdin.read(1)
    allow_heartbeat.set()
    time.sleep(120)
'''
    process = subprocess.Popen([sys.executable, "-c", code], env=env,
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        assert await asyncio.wait_for(asyncio.to_thread(process.stdout.readline), 20) == "locked\n"
        await async_db_session.execute(update(BackgroundTask).where(BackgroundTask.id == task_id)
                                      .values(status=TaskStatus.RUNNING,
                                              updated_at=datetime.now(timezone.utc) - timedelta(seconds=400)))
        await async_db_session.commit()
        # 対象の試験用所有接続だけを切る。DBや他の処理は停止しない。
        owner = (await async_db_session.execute(text(
            "SELECT pid FROM pg_locks WHERE locktype='advisory' AND granted "
            "AND ((classid::bigint << 32) | objid::bigint) = :key"
        ), {"key": _lock_key(task_id)})).scalar_one()
        assert await async_db_session.scalar(select(func.pg_terminate_backend(owner)))
        await async_db_session.commit()
        assert await asyncio.to_thread(recover_stopped_tasks, _url(async_db_engine)) == 0
        assert process.poll() is None  # DBロックを失っても本体が生きている間は中断にしない
        process.stdin.write("x")
        process.stdin.flush()
        assert await asyncio.to_thread(process.wait, 10) == 70
        await async_db_session.execute(update(BackgroundTask).where(BackgroundTask.id == task_id)
                                      .values(updated_at=datetime.now(timezone.utc) - timedelta(seconds=400)))
        await async_db_session.commit()
        assert await asyncio.to_thread(recover_stopped_tasks, _url(async_db_engine)) == 1
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)
        process.stdout.close()
        process.stderr.close()
        process.stdin.close()


async def test_failure_before_task_body_is_recorded(
    async_db_session, async_db_engine, test_organization, test_user,
):
    from src.tasks.task_recovery import BackgroundTaskLease, RecoverableTask
    _, task = await _seed(async_db_session, test_organization, test_user,
                          status=TaskStatus.PENDING, managed=False)
    task_id = task.id
    class NeverStarted(RecoverableTask):
        def run(self, task_db_id):
            raise AssertionError("本体に入ってはいけない")
    with patch.object(settings, "DATABASE_URL", _url(async_db_engine)), \
            patch.object(BackgroundTaskLease, "__enter__", side_effect=RuntimeError("start failed")):
        with pytest.raises(RuntimeError, match="start failed"):
            await asyncio.to_thread(NeverStarted(), task_db_id=str(task_id))
    stopped = await _load(async_db_session, task_id)
    assert stopped.status == TaskStatus.FAILED
    assert stopped.result["retryable"] is True


async def test_replacement_fork_waits_until_parent_recovery_connection_is_closed(async_db_engine):
    code = '''
import os, threading, time
from types import SimpleNamespace
from unittest.mock import patch
from sqlalchemy import select, literal
from src.tasks import task_recovery as recovery
with patch.object(recovery, "RecoveryLoop", return_value=SimpleNamespace(
        thread=SimpleNamespace(start=lambda: None, is_alive=lambda: False))):
    recovery.start_task_recovery()
holding = threading.Event()
release = threading.Event()
state = {"closed": False}
def database_work():
    with recovery._recovery_fork_lock:
        engine = recovery._engine(None)
        with engine.connect() as connection:
            assert connection.scalar(select(literal(1))) == 1
            holding.set()
            release.wait(10)
        engine.dispose()
        state["closed"] = True
thread = threading.Thread(target=database_work)
thread.start()
assert holding.wait(10)
threading.Timer(0.3, release.set).start()
started = time.monotonic()
pid = os.fork()
if pid == 0:
    unlocked = recovery._recovery_fork_lock.acquire(blocking=False)
    os._exit(0 if state["closed"] and unlocked else 1)
assert time.monotonic() - started >= 0.2
assert os.waitpid(pid, 0)[1] == 0
thread.join(10)
print("fork after close", flush=True)
'''
    process = subprocess.Popen([sys.executable, "-c", code],
                               env={**os.environ, "DATABASE_URL": _url(async_db_engine)},
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
    try:
        stdout, stderr = await asyncio.to_thread(process.communicate, timeout=20)
        assert process.returncode == 0, stderr
        assert stdout.strip() == "fork after close"
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=10)


@pytest.mark.parametrize("previous_boot", [False, True])
async def test_owner_from_another_boot_or_container_uses_safe_deadline(
    async_db_session, async_db_engine, test_organization, test_user, previous_boot,
):
    from src.tasks.task_recovery import recover_stopped_tasks
    _, task = await _seed(async_db_session, test_organization, test_user)
    task_id = task.id
    owner = (task.result["recovery_owner"] if previous_boot
             else {"node": "another-container"})
    task.result = {**task.result, "recovery_owner": {**owner, "boot": "previous-boot"}}
    task.updated_at = datetime.now(timezone.utc) - timedelta(seconds=400)
    await async_db_session.commit()
    # 同じ入れ物でOSが再起動した時は短い猶予、別の入れ物なら上限まで保護する。
    assert await asyncio.to_thread(recover_stopped_tasks, _url(async_db_engine)) == int(previous_boot)
    if previous_boot:
        return
    await async_db_session.execute(update(BackgroundTask).where(BackgroundTask.id == task_id)
                                  .values(updated_at=datetime.now(timezone.utc) - timedelta(seconds=90000)))
    await async_db_session.commit()
    assert await asyncio.to_thread(recover_stopped_tasks, _url(async_db_engine)) == 1


# 合成の仕事だけを一時停止する実worker用の注入。製品のサービスは変更せず、外部AIを呼ばない。
PROBE_MODULE = '''
import asyncio, os
from pathlib import Path
from src.main import app
from src.celery_app import celery_app
from src.tasks import calculation_tasks
from src.services.import_pipeline_service import ImportPipelineService
celery_app.conf.task_default_queue = os.environ["RECOVERY_PROBE_QUEUE"]
probe_dir = Path(os.environ["RECOVERY_PROBE_DIR"])
original_sync = calculation_tasks.sync_walls_before_calculation
async def pause(project_id):
    (probe_dir / str(project_id)).write_text(str(os.getpid()))
    if not (probe_dir / "resume").exists():
        await asyncio.sleep(120)
async def sync(db, project_id):
    await pause(project_id)
    return await original_sync(db, project_id)
async def pipeline(**kwargs):
    await kwargs["progress"].report("TEST_WAIT", 47, "試験用の待機")
    await pause(kwargs["project_id"])
    return {"status": "SUCCESS", "members_created": 0, "data_committed": False,
            "calculation_completed": False}
calculation_tasks.sync_walls_before_calculation = sync
ImportPipelineService.run_import_pipeline = staticmethod(pipeline)
'''


async def _eventually(check, *, seconds=25):
    deadline = asyncio.get_running_loop().time() + seconds
    while asyncio.get_running_loop().time() < deadline:
        value = await check()
        if value:
            return value
        await asyncio.sleep(0.2)
    raise AssertionError("期限内に期待した状態になりませんでした")


@pytest.mark.parametrize("kind,kill_worker", [("calculation", False), ("import", True)])
async def test_http_redis_worker_kill_and_retry(
    async_db_session, async_db_engine, test_organization, test_user, auth_cookies, tmp_path,
    kind, kill_worker,
):
    """実HTTP→Redis→prefork。子の強制終了は定期、全worker停止は再起動時に回収する。"""
    project = Project(id=uuid4(), organization_id=test_organization.id, created_by=test_user.id,
                      name="処理担当停止の通し試験", settings={"status": "draft"})
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    async_db_session.add_all([project, floor])
    await async_db_session.commit()
    project_id, floor_id = project.id, floor.id
    queue = f"recovery-{uuid4().hex}"
    env = {**os.environ, "DATABASE_URL": _url(async_db_engine), "REDIS_URL": settings.REDIS_URL,
           "TASK_HEARTBEAT_INTERVAL_SECONDS": "1", "TASK_RECOVERY_INTERVAL_SECONDS": "1",
           "TASK_RECOVERY_STALE_SECONDS": "4", "ALLOW_MOCK_AI_IMPORT": "true",
           "RECOVERY_PROBE_QUEUE": queue, "RECOVERY_PROBE_DIR": str(tmp_path),
           "PYTHONPATH": os.pathsep.join([str(tmp_path), str(Path.cwd())])}
    (tmp_path / "recovery_probe.py").write_text(PROBE_MODULE)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    processes = []
    with (tmp_path / "processes.log").open("w") as log:
        def start(command):
            process = subprocess.Popen(command, env=env, stdout=log, stderr=log, start_new_session=True)
            processes.append(process)
            return process

        def start_worker():
            return start([sys.executable, "-m", "celery", "-A", "recovery_probe:celery_app", "worker",
                          "--pool=prefork", "--concurrency=1", "--loglevel=WARNING",
                          "--without-gossip", "--without-mingle", "--hostname", f"{queue}@%h", "-Q", queue])
        start([sys.executable, "-m", "uvicorn", "recovery_probe:app", "--host", "127.0.0.1", "--port", str(port)])
        worker = start_worker()
        try:
            async with AsyncClient(base_url=f"http://127.0.0.1:{port}", cookies=auth_cookies, timeout=10) as http:
                async def healthy():
                    try:
                        return (await http.get("/api/health")).status_code == 200
                    except Exception:
                        return False
                await _eventually(healthy)

                async def submit():
                    if kind == "calculation":
                        response = await http.post(f"/api/projects/{project_id}/calculation/recalc")
                        assert response.status_code == 202, response.text
                    else:
                        response = await http.post(f"/api/projects/{project_id}/floors/{floor_id}/import/ai?use_mock=true",
                                                   files={"file": ("synthetic.txt", b"synthetic", "text/plain")})
                        assert response.status_code in (200, 202), response.text
                    return response.json()["task_id"]

                task_id = await submit()
                async def started():
                    response = (await http.get(f"/api/spatial-calc/tasks/{task_id}")).json()
                    return response if response["status"] == "RUNNING" and (tmp_path / str(project_id)).exists() else None
                await _eventually(started)
                # 上限より長く待っても本当の仕事は中断されない。
                await asyncio.sleep(5)
                assert (await http.get(f"/api/spatial-calc/tasks/{task_id}")).json()["status"] == "RUNNING"
                if kill_worker:
                    os.killpg(worker.pid, signal.SIGKILL)
                    await asyncio.to_thread(worker.wait, 10)
                    await asyncio.sleep(5)
                    assert (await http.get(f"/api/spatial-calc/tasks/{task_id}")).json()["status"] == "RUNNING"
                    worker = start_worker()
                else:
                    child_pid = int((tmp_path / str(project_id)).read_text())
                    assert child_pid != worker.pid
                    os.kill(child_pid, signal.SIGKILL)

                async def interrupted():
                    response = (await http.get(f"/api/spatial-calc/tasks/{task_id}")).json()
                    return response if response["status"] == "FAILED" else None
                stopped = await _eventually(interrupted)
                assert stopped["result"]["status"] == "interrupted"
                assert stopped["result"]["retryable"] is True
                assert not (await http.get(f"/api/projects/{project_id}/tasks/active")).json()["tasks"]
                (tmp_path / "resume").touch()
                retry_id = await submit()
                assert retry_id != task_id
                async def finished():
                    response = (await http.get(f"/api/spatial-calc/tasks/{retry_id}")).json()
                    if response["status"] == "FAILED":
                        raise AssertionError(response)
                    return response if response["status"] == "COMPLETED" else None
                await _eventually(finished)
        except BaseException:
            log.flush()
            print((tmp_path / "processes.log").read_text(errors="replace")[-12000:])
            raise
        finally:
            for process in reversed(processes):
                if process.poll() is None:
                    os.killpg(process.pid, signal.SIGTERM)
                    try:
                        await asyncio.to_thread(process.wait, 5)
                    except subprocess.TimeoutExpired:
                        os.killpg(process.pid, signal.SIGKILL)
                        await asyncio.to_thread(process.wait, 5)
