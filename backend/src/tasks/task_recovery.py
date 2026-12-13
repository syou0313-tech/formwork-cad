"""停止した処理を終端する。業務データ・数量・費用予約は変更せず、自動再送もしない。

updated_at を心拍に再利用する。業務処理とは別接続の所有ロックとOSの所有ロックで、
心拍が遅れたりDB接続だけを失った生存処理を保護する。接続を失った子は次の心拍で
終了する。旧版や別の入れ物の仕事は生死を確かめられないので、時間上限まで保護する。
"""
from datetime import timedelta
import fcntl
import hashlib
import inspect
import logging
import os
from pathlib import Path
import socket
import tempfile
from threading import Event, Lock, Thread
from uuid import UUID

from celery import Task
from celery.exceptions import Ignore
from sqlalchemy import case, create_engine, func, literal, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from src.config import settings
from src.db.models import BackgroundTask, TaskStatus

logger = logging.getLogger(__name__)
INTERRUPTED_MESSAGE = (
    "処理が中断しました。再実行できます。"
    "途中まで保存されている可能性があります。案件を再読み込みして確認してください。"
)
_recovery_fork_lock = Lock()
_fork_handlers_registered = False


def _owner():
    # 同じ処理担当の入れ物だけがOSの所有ロックを確かめられる。名前自体はAPIへ出さない。
    return {"node": hashlib.sha256(socket.gethostname().encode()).hexdigest(),
            "boot": Path("/proc/sys/kernel/random/boot_id").read_text().strip()}


def _local_lock(task_id):
    directory = Path(tempfile.gettempdir()) / "formwork-task-leases"
    directory.mkdir(mode=0o700, exist_ok=True)
    path = directory / str(task_id)
    handle = path.open("a")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        return None
    return handle


def _owner_alive(task_id, owner):
    local = _owner()
    if not isinstance(owner, dict) or owner.get("node") != local["node"] or not owner.get("boot"):
        return None  # 別の入れ物の生死は推測しない
    if owner.get("boot") != local["boot"]:
        return False  # 同じ入れ物でOSが再起動した
    handle = _local_lock(task_id)
    if handle is None:
        return True
    Path(handle.name).unlink(missing_ok=True)
    handle.close()
    return False


def _engine(database_url):
    # 接続は fork 後に作り、pool に返さず閉じる。セッションロックを次の仕事へ残さない。
    return create_engine(
        make_url(database_url or settings.DATABASE_URL).set(drivername="postgresql+psycopg2"),
        poolclass=NullPool,
        connect_args={"connect_timeout": 5, "keepalives_idle": 30,
                      "keepalives_interval": 10, "keepalives_count": 3, "options": (
            "-c statement_timeout=5000 -c lock_timeout=1000 "
            "-c tcp_keepalives_idle=30 -c tcp_keepalives_interval=10 -c tcp_keepalives_count=3"
        )},
    )


def _lock_key(task_id):
    # 案件の積算ロックとは別の名前空間。衝突時も回収を遅らせる側に倒れる。
    task_id = UUID(str(task_id))
    return int.from_bytes(hashlib.sha256(f"background-task:{task_id}".encode()).digest()[:8],
                          "big", signed=True)


def _merge(patch):
    previous = case(
        (func.jsonb_typeof(BackgroundTask.result) == "object", BackgroundTask.result),
        else_=func.jsonb_build_object("previous_result", BackgroundTask.result),
    )
    return previous.op("||")(literal(patch, type_=JSONB))


class BackgroundTaskLease:
    """1つの配送の所有と心拍。重複・中止・終端済み配送は業務処理へ入れない。"""

    def __init__(self, task_id, database_url=None, *, heartbeat_seconds=None):
        self.task_id = UUID(str(task_id))
        self.engine = _engine(database_url)
        self.connection = None
        self.stop = Event()
        self.thread = None
        self.local_lock = None
        self.interval = (settings.TASK_HEARTBEAT_INTERVAL_SECONDS
                         if heartbeat_seconds is None else heartbeat_seconds)

    def __enter__(self):
        try:
            self.local_lock = _local_lock(self.task_id)
            if self.local_lock is None:
                raise Ignore()
            self.connection = self.engine.connect()
            if not self.connection.scalar(select(func.pg_try_advisory_lock(_lock_key(self.task_id)))):
                raise Ignore()
            claimed = self.connection.execute(
                update(BackgroundTask).where(BackgroundTask.id == self.task_id,
                                             BackgroundTask.status == TaskStatus.PENDING)
                .values(result=_merge({"recovery_guard": 1, "recovery_owner": _owner()}))
                .returning(BackgroundTask.id)
            ).scalar_one_or_none()
            self.connection.commit()
            if claimed is None:
                raise Ignore()
            self.thread = Thread(target=self._heartbeat, name="background-task-heartbeat", daemon=True)
            self.thread.start()
            return self
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def _heartbeat(self):
        while not self.stop.wait(self.interval):
            try:
                self.connection.execute(
                    update(BackgroundTask).where(BackgroundTask.id == self.task_id,
                                                 BackgroundTask.status == TaskStatus.RUNNING)
                    .values(updated_at=func.clock_timestamp())
                )
                self.connection.commit()
            except Exception as exc:
                # 完了・進捗の書込が行を握っているだけなら所有接続は生きている。
                # 心拍を書けなくても所有ロックが保護するので、次回を待つ。
                if isinstance(exc, DBAPIError) and getattr(exc.orig, "pgcode", None) in ("55P03", "57014"):
                    try:
                        self.connection.rollback()
                        continue
                    except Exception:
                        pass
                # 回収後も旧処理が書き続ける窓を作らない。Celery prefork の当該子だけを終了する。
                # DBの例外本文には接続情報が入り得るため、型だけを記録する。
                logger.error("仕事の所有接続を失ったため処理を終了します: %s", type(exc).__name__)
                os._exit(70)

    def __exit__(self, *_exc):
        self.stop.set()
        try:
            if self.thread is not None:
                self.thread.join()  # DBの待ち時間は上のstatement_timeoutで制限
            if self.connection is not None:
                self.connection.close()
        finally:
            self.engine.dispose()
            if self.local_lock is not None:
                # 本体が抜けた後だけ外す。強制終了の空ファイルは次回の回収時に消す。
                try:
                    Path(self.local_lock.name).unlink(missing_ok=True)
                finally:
                    self.local_lock.close()


class RecoverableTask(Task):
    """Celeryの実行境界で保護する。直接runする試験・旧形式配送に別行を推測しない。"""
    abstract = True

    def __call__(self, *args, **kwargs):
        arguments = inspect.signature(self.run).bind(*args, **kwargs).arguments
        task_id = arguments.get("task_record_id") or arguments.get("task_db_id")
        if task_id is None:
            return super().__call__(*args, **kwargs)
        try:
            with BackgroundTaskLease(task_id):
                return super().__call__(*args, **kwargs)
        except Ignore:
            raise
        except Exception:
            # 所有接続の準備はtask本体のtryより前。そこだけが失敗した場合も待機中に残さない。
            try:
                _fail_pending_start(task_id)
            except Exception as exc:
                logger.error("仕事の開始失敗を記録できませんでした: %s", type(exc).__name__)
            raise


def _mark_interrupted(connection, task_id, now):
    connection.execute(update(BackgroundTask).where(BackgroundTask.id == task_id).values(
        status=TaskStatus.FAILED, error=INTERRUPTED_MESSAGE,
        result=_merge({"status": "interrupted", "phase": "INTERRUPTED",
                       "error_code": "E_TASK_INTERRUPTED", "message": INTERRUPTED_MESSAGE,
                       "retryable": True, "data_may_be_partial": True,
                       "interrupted_at": now.isoformat(), "ai_note": None}),
        updated_at=now,
    ))


def _fail_pending_start(task_id):
    engine = _engine(None)
    try:
        with engine.begin() as connection:
            if not connection.scalar(select(func.pg_try_advisory_xact_lock(_lock_key(task_id)))):
                return
            row = connection.execute(select(BackgroundTask.id).where(
                BackgroundTask.id == UUID(str(task_id)), BackgroundTask.status == TaskStatus.PENDING,
            ).with_for_update(skip_locked=True)).first()
            if row is not None:
                _mark_interrupted(connection, row.id, connection.scalar(select(func.clock_timestamp())))
    finally:
        engine.dispose()


def _hard_limit(name):
    # 完全な既知prefix + UUIDだけ。他の仕事を名前の部分一致で回収しない。
    prefixes = (
        ("Calculate Quantities for Project ", settings.CALCULATION_TASK_TIME_LIMIT_SECONDS + 60),
        ("ai-import-", settings.IMPORT_TASK_TIME_LIMIT_SECONDS + 60),
        ("ai-import-batch-", settings.IMPORT_TASK_TIME_LIMIT_SECONDS + 60),
        ("ai-classify-", settings.IMPORT_TASK_TIME_LIMIT_SECONDS + 60),
        ("watch-words-", 3600),
        ("reading-v2-saved-", 3660),
        ("reading-v2-pilot-", 120),
        ("reading-v2-pilot-calc-", 120),
    )
    for prefix, seconds in prefixes:
        if name.startswith(prefix):
            suffix = name[len(prefix):]
            if prefix == "watch-words-" and suffix.endswith("-upload"):
                suffix = suffix[:-7]
            try:
                if str(UUID(suffix)) == suffix:
                    return seconds
            except ValueError:
                pass
    return None


def recover_stopped_tasks(database_url=None):
    """時刻・所有ロック・行ロックで再検査し、対象行だけ中断にする。何度でも呼べる。"""
    # workerが子を補充forkする時に、親の回収接続を子へ継承させない。
    with _recovery_fork_lock:
        return _recover_stopped_tasks(database_url)


def _recover_stopped_tasks(database_url):
    engine = _engine(database_url)
    recovered = 0
    try:
        # 最初の検索は絞り込みだけ。行ごとに新しい取引で心拍・完了・他の回収との競合を確認する。
        with engine.connect() as connection:
            candidates = connection.execute(select(BackgroundTask.id).where(
                BackgroundTask.status.in_([TaskStatus.RUNNING, TaskStatus.PENDING]),
                BackgroundTask.updated_at <= func.clock_timestamp() - timedelta(
                    seconds=settings.TASK_RECOVERY_STALE_SECONDS),
            )).scalars().all()
        for task_id in candidates:
            with engine.begin() as connection:
                if not connection.scalar(select(func.pg_try_advisory_xact_lock(_lock_key(task_id)))):
                    continue
                row = connection.execute(select(BackgroundTask).where(
                    BackgroundTask.id == task_id,
                    BackgroundTask.status.in_([TaskStatus.RUNNING, TaskStatus.PENDING]),
                ).with_for_update(skip_locked=True)).first()
                if row is None:
                    continue
                hard_limit = _hard_limit(row.name)
                if hard_limit is None:
                    continue
                result = row.result if isinstance(row.result, dict) else {}
                alive = _owner_alive(task_id, result.get("recovery_owner"))
                if alive:
                    continue  # DB接続だけが落ちても本体が動いていれば回収しない
                # 所有を準備した直後・業務claimより前に死んだ場合も回収する。
                # まだ配送待ちの行（印なし）は新たに期限切れにしない。
                if row.status == TaskStatus.PENDING and result.get("recovery_guard") != 1:
                    continue
                timeout = (settings.TASK_RECOVERY_STALE_SECONDS
                           if result.get("recovery_guard") == 1 and alive is False else hard_limit)
                now = connection.scalar(select(func.clock_timestamp()))
                if row.updated_at > now - timedelta(seconds=timeout):
                    continue
                _mark_interrupted(connection, task_id, now)
                recovered += 1
        if recovered:
            logger.info("停止した仕事を中断にしました: %d 件", recovered)
        return recovered
    finally:
        engine.dispose()


class RecoveryLoop:
    """worker_ready後すぐに1回、以後定期。別のbeatや空いている実行枠を要しない。"""
    def __init__(self):
        self.stop = Event()
        self.thread = Thread(target=self.run, name="background-task-recovery", daemon=True)

    def run(self):
        # 反映の後の確かめ（c7_deploy.py）が、この行で回収が動き始めたことを見る
        logger.info("停止した仕事の回収を始めます（%d 秒ごと）", settings.TASK_RECOVERY_INTERVAL_SECONDS)
        while not self.stop.is_set():
            try:
                recover_stopped_tasks()
            except Exception as exc:
                logger.error("停止した仕事の回収に失敗しました: %s", type(exc).__name__)
            self.stop.wait(settings.TASK_RECOVERY_INTERVAL_SECONDS)


_loop = None


def start_task_recovery(**_kwargs):
    global _loop, _fork_handlers_registered
    if not _fork_handlers_registered:
        os.register_at_fork(before=_recovery_fork_lock.acquire,
                            after_in_parent=_recovery_fork_lock.release,
                            after_in_child=_recovery_fork_lock.release)
        _fork_handlers_registered = True
    if _loop is None or not _loop.thread.is_alive():
        _loop = RecoveryLoop()
        _loop.thread.start()


def stop_task_recovery(**_kwargs):
    if _loop is not None:
        _loop.stop.set()
