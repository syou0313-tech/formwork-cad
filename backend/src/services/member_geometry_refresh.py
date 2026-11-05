"""部材編集のあとに走る、裏の形状更新の唯一の入口。

なぜ要るか（2026-11-05 接続枯渇の修正）:
    旧実装は閉じた要求のセッションを BackgroundTasks に渡していた。依存の後始末は
    応答より先に走るので、裏の処理は閉じたセッションで新しい接続を借り直し、途中で
    例外が出ると誰も返さない。1 人の貼り付けで接続プールが尽き、全利用者が止まった。

守ること:
    - 裏の処理は必ずここを通し、自前のセッションで接続を返す。要求の db を渡さない
      （tests/test_background_geometry_refresh.py が走査で確かめる）。
    - 接続を持つのは ``async with`` の中だけ。待つ時は接続を持たない。
    - 失敗は必ずログに出し、外へ投げない。数量の正は積算実行だけで、ここは数量列を書かない
      （開口の裏の処理が書くのは openings と控除判定の根拠だけ）。

集約と同時実行の制限は 1 プロセス内だけ有効である（uvicorn は 1 プロセスで動かしている）。
再起動で待ち行列は消えるが、3D 表示が再計算まで古いままになるだけで、案件の
calculation_stale_at は残るので数量は確定扱いにならない。
"""
import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Iterable
from uuid import UUID

from fastapi import BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession

from src.db import session as db_session
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2

logger = logging.getLogger(__name__)

QUIET_SECONDS = 1.5  # 最後の投入からこの時間静かなら実行する
MAX_WAIT_SECONDS = 10.0  # 投入が続いても、最初の投入からこの時間で実行する
MAX_CONCURRENT = db_session.BACKGROUND_POOL_SIZE  # 同時に走る裏の処理の上限

_quiet_seconds = QUIET_SECONDS
_max_wait_seconds = MAX_WAIT_SECONDS
_session_factory: Callable[[], AsyncSession] | None = None
_semaphore = asyncio.Semaphore(MAX_CONCURRENT)
_pending: dict[UUID, set[UUID]] = {}
_first_at: dict[UUID, float] = {}
_last_at: dict[UUID, float] = {}
_draining: set[UUID] = set()


def configure(
    session_factory: Callable[[], AsyncSession] | None = None,
    quiet_seconds: float | None = None,
    max_wait_seconds: float | None = None,
) -> None:
    """試験用の差し替え。引数なしで既定へ戻す。待ち行列とセマフォも作り直す。"""
    global _session_factory, _quiet_seconds, _max_wait_seconds, _semaphore
    _session_factory = session_factory
    _quiet_seconds = QUIET_SECONDS if quiet_seconds is None else quiet_seconds
    _max_wait_seconds = MAX_WAIT_SECONDS if max_wait_seconds is None else max_wait_seconds
    _semaphore = asyncio.Semaphore(MAX_CONCURRENT)
    _pending.clear()
    _first_at.clear()
    _last_at.clear()
    _draining.clear()


def _open_session() -> AsyncSession:
    factory = _session_factory or db_session.background_session_maker
    return factory()


def schedule_geometry_refresh(
    background_tasks: BackgroundTasks, project_id: UUID, member_ids: Iterable[UUID],
) -> None:
    """応答の後に形状更新を予約する。API から予約する場所はここだけにする。"""
    background_tasks.add_task(enqueue_geometry_refresh, project_id, set(member_ids))


async def enqueue_geometry_refresh(project_id: UUID, member_ids: Iterable[UUID]) -> None:
    """案件ごとに部材を集約し、静かになってから 1 回だけ形状更新を実行する。

    同じ案件の処理が既に待機中か実行中なら、部材を足すだけで戻る（そちらが拾う）。
    """
    member_ids = set(member_ids)
    if not member_ids:
        return
    now = time.monotonic()
    _pending.setdefault(project_id, set()).update(member_ids)
    _first_at.setdefault(project_id, now)
    _last_at[project_id] = now
    if project_id in _draining:
        return

    _draining.add(project_id)
    try:
        while _pending.get(project_id):
            await _wait_until_settled(project_id)
            ids = _pending.pop(project_id, set())
            _first_at.pop(project_id, None)
            _last_at.pop(project_id, None)
            if ids:
                await _run(project_id, ids)
    finally:
        _draining.discard(project_id)


async def _wait_until_settled(project_id: UUID) -> None:
    """接続を持たずに待つ。"""
    while True:
        now = time.monotonic()
        remaining = min(
            _last_at[project_id] + _quiet_seconds - now,
            _first_at[project_id] + _max_wait_seconds - now,
        )
        if remaining <= 0:
            return
        await asyncio.sleep(remaining)


async def _run(project_id: UUID, member_ids: set[UUID]) -> None:
    async with _semaphore:
        try:
            async with _open_session() as db:
                try:
                    # 再計算と重なる時と、再計算が編集を取り込み済みの時は中でやめる
                    await SpatialCalculationServiceV2.refresh_cluster_geometry(
                        db, project_id, member_ids,
                    )
                except Exception:
                    await db.rollback()
                    raise
        except Exception:
            logger.exception(
                "裏の形状更新に失敗 project=%s members=%s",
                project_id, sorted(str(i) for i in member_ids),
            )


async def run_with_own_session(label: str, fn: Callable[[AsyncSession], Awaitable[None]]) -> None:
    """開口など、部材の形状更新以外の裏の処理を同じ規則（同時数・自前の接続・ログ）で動かす。"""
    async with _semaphore:
        try:
            async with _open_session() as db:
                try:
                    await fn(db)
                except Exception:
                    await db.rollback()
                    raise
        except Exception:
            logger.exception("裏の処理に失敗 label=%s", label)
