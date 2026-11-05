"""
進捗管理サービス
翔理論準拠: 堅牢なリアルタイム進捗更新

Redis連携によるSSE/ポーリング両対応の進捗管理
フォールバック機構により、Redis障害時も動作継続
"""
import asyncio
import json
import logging
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from typing import Optional
from uuid import UUID

logger = logging.getLogger(__name__)

# Observers are scoped to one task context, never shared across worker jobs.
_progress_observer = ContextVar("calculation_progress_observer", default=None)


class ProgressData:
    """進捗データ構造体"""
    
    def __init__(
        self,
        task_id: str,
        percent: int = 0,
        message: str = "",
        phase: str = "",
        current_item: int = 0,
        total_items: int = 0,
        started_at: Optional[str] = None,
        updated_at: Optional[str] = None,
        error: Optional[str] = None
    ):
        self.task_id = task_id
        self.percent = percent
        self.message = message
        self.phase = phase
        self.current_item = current_item
        self.total_items = total_items
        self.started_at = started_at or datetime.now().isoformat()
        self.updated_at = updated_at or datetime.now().isoformat()
        self.error = error
    
    def to_dict(self) -> dict:
        return {
            "task_id": self.task_id,
            "percent": self.percent,
            "message": self.message,
            "phase": self.phase,
            "current_item": self.current_item,
            "total_items": self.total_items,
            "started_at": self.started_at,
            "updated_at": self.updated_at,
            "error": self.error
        }
    
    @classmethod
    def from_dict(cls, data: dict) -> "ProgressData":
        return cls(
            task_id=data.get("task_id", ""),
            percent=int(data.get("percent", 0)),
            message=data.get("message", ""),
            phase=data.get("phase", ""),
            current_item=int(data.get("current_item", 0)),
            total_items=int(data.get("total_items", 0)),
            started_at=data.get("started_at"),
            updated_at=data.get("updated_at"),
            error=data.get("error")
        )


class ProgressService:
    """
    進捗管理サービス
    
    翔理論準拠:
    - Redis優先、インメモリフォールバック
    - 障害耐性: Redisダウン時も動作継続
    - TTL管理: 24時間後に自動クリーンアップ
    """
    
    # インメモリフォールバック用ストレージ
    _memory_store: dict = {}
    
    # 設定
    REDIS_KEY_PREFIX = "formwork:progress:"
    DEFAULT_TTL_SECONDS = 86400  # 24時間
    
    @classmethod
    @contextmanager
    def observe(cls, task_id: str, callback):
        """Forward pipeline progress to the owning task's durable reporter."""
        token = _progress_observer.set((task_id, callback))
        try:
            yield
        finally:
            _progress_observer.reset(token)

    @staticmethod
    async def _close_redis(client):
        if client is not None:
            try:
                await client.aclose()
            except Exception:
                logger.warning("Redis progress connection cleanup failed", exc_info=True)

    @classmethod
    async def _get_redis(cls):
        """Own each connection within the operation's event loop.

        Celery starts a new asyncio loop for each job. A process-global async
        pool would retain connections owned by a loop that has already closed.
        """
        client = None
        try:
            import redis.asyncio as redis
            from src.config import settings
            client = redis.from_url(settings.REDIS_URL, decode_responses=True,
                                    socket_connect_timeout=1, socket_timeout=1)
            await client.ping()
            return client
        except asyncio.CancelledError:
            await cls._close_redis(client)
            raise
        except Exception as exc:
            await cls._close_redis(client)
            logger.warning("Redis connection failed, using memory fallback: %s", exc)
            return None

    @classmethod
    async def start_task(
        cls,
        task_id: str,
        total_items: int = 0,
        message: str = "タスク開始"
    ) -> ProgressData:
        """
        タスクの進捗追跡を開始
        
        Args:
            task_id: タスク識別子
            total_items: 処理対象の総数
            message: 開始メッセージ
        
        Returns:
            ProgressData: 初期進捗データ
        """
        progress = ProgressData(
            task_id=task_id,
            percent=0,
            message=message,
            phase="STARTED",
            total_items=total_items,
            current_item=0
        )
        
        await cls._save_progress(progress)
        logger.info(f"Task started: {task_id} (total_items={total_items})")
        return progress
    
    @classmethod
    async def update_progress(
        cls,
        task_id: str,
        percent: Optional[int] = None,
        message: Optional[str] = None,
        phase: Optional[str] = None,
        current_item: Optional[int] = None,
        total_items: Optional[int] = None
    ) -> ProgressData:
        """
        進捗を更新
        
        Args:
            task_id: タスク識別子
            percent: 進捗率 (0-100)
            message: 状態メッセージ
            phase: 処理フェーズ名
            current_item: 現在処理中のアイテム番号
            total_items: 総アイテム数
        
        Returns:
            ProgressData: 更新後の進捗データ
        """
        # 既存データを取得
        existing = await cls.get_progress(task_id)
        
        # 更新
        if percent is not None:
            existing.percent = min(100, max(0, percent))  # 0-100にクランプ
        if message is not None:
            existing.message = message
        if phase is not None:
            existing.phase = phase
        if current_item is not None:
            existing.current_item = current_item
        if total_items is not None:
            existing.total_items = total_items
        
        # 自動進捗計算（current_itemとtotal_itemsから）
        if existing.total_items > 0 and percent is None and current_item is not None:
            existing.percent = int((existing.current_item / existing.total_items) * 100)
        
        existing.updated_at = datetime.now().isoformat()
        
        await cls._save_progress(existing)
        
        # デバッグログ（10%刻みでのみ出力）
        if existing.percent % 10 == 0:
            logger.debug(f"Progress {task_id}: {existing.percent}% - {existing.message}")
        
        return existing
    
    @classmethod
    async def complete_task(
        cls,
        task_id: str,
        message: str = "完了"
    ) -> ProgressData:
        """
        タスクを完了としてマーク
        """
        return await cls.update_progress(
            task_id=task_id,
            percent=100,
            message=message,
            phase="COMPLETED"
        )
    
    @classmethod
    async def fail_task(
        cls,
        task_id: str,
        error: str
    ) -> ProgressData:
        """
        タスクを失敗としてマーク
        """
        existing = await cls.get_progress(task_id)
        existing.phase = "FAILED"
        existing.error = error
        existing.updated_at = datetime.now().isoformat()
        
        await cls._save_progress(existing)
        logger.error(f"Task failed: {task_id} - {error}")
        return existing
    
    @classmethod
    async def get_progress(cls, task_id: str) -> ProgressData:
        """
        進捗を取得
        
        タスクが存在しない場合は新規作成
        """
        redis = await cls._get_redis()
        
        if redis:
            try:
                key = f"{cls.REDIS_KEY_PREFIX}{task_id}"
                data = await redis.get(key)
                if data:
                    return ProgressData.from_dict(json.loads(data))
            except Exception as e:
                logger.warning(f"Redis read failed, using memory: {e}")
            finally:
                await cls._close_redis(redis)
        
        # メモリフォールバック
        if task_id in cls._memory_store:
            return ProgressData.from_dict(cls._memory_store[task_id])
        
        # 新規作成
        return ProgressData(task_id=task_id)
    
    @classmethod
    async def _save_progress(cls, progress: ProgressData) -> None:
        """進捗を保存"""
        observer = _progress_observer.get()
        if observer is not None and observer[0] == progress.task_id:
            try:
                await observer[1](progress)
            except Exception:
                logger.warning("Task progress forwarding failed", exc_info=True)
        redis = await cls._get_redis()
        data = progress.to_dict()
        
        if redis:
            try:
                key = f"{cls.REDIS_KEY_PREFIX}{progress.task_id}"
                await redis.set(key, json.dumps(data), ex=cls.DEFAULT_TTL_SECONDS)
                return
            except Exception as e:
                logger.warning(f"Redis write failed, using memory: {e}")
            finally:
                await cls._close_redis(redis)
        
        # メモリフォールバック
        cls._memory_store[progress.task_id] = data
        
        # メモリストアのクリーンアップ（100件超えたら古いものを削除）
        if len(cls._memory_store) > 100:
            oldest_key = next(iter(cls._memory_store))
            del cls._memory_store[oldest_key]
    
    @classmethod
    async def delete_progress(cls, task_id: str) -> None:
        """進捗データを削除"""
        redis = await cls._get_redis()
        
        if redis:
            try:
                key = f"{cls.REDIS_KEY_PREFIX}{task_id}"
                await redis.delete(key)
            except Exception as e:
                logger.warning(f"Redis delete failed: {e}")
            finally:
                await cls._close_redis(redis)
        
        # メモリからも削除
        cls._memory_store.pop(task_id, None)
    
    @classmethod
    async def subscribe_progress(cls, task_id: str):
        """
        進捗のSSEストリームを生成（Generator）
        
        Yields:
            str: JSON形式の進捗データ
        """
        while True:
            progress = await cls.get_progress(task_id)
            yield f"data: {json.dumps(progress.to_dict())}\n\n"
            
            if progress.phase in ("COMPLETED", "FAILED"):
                break
            
            await asyncio.sleep(0.5)  # 500ms間隔


# 便利関数（コンテキストマネージャ的な使い方）
class ProgressTracker:
    """
    進捗追跡のコンテキストマネージャ
    
    使用例:
    ```python
    async with ProgressTracker("task-123", total_items=100) as tracker:
        for i, item in enumerate(items):
            await tracker.update(i + 1, f"Processing {item}")
    ```
    """
    
    def __init__(self, task_id: str, total_items: int = 0, start_message: str = "開始"):
        self.task_id = task_id
        self.total_items = total_items
        self.start_message = start_message
    
    async def __aenter__(self):
        await ProgressService.start_task(
            self.task_id,
            total_items=self.total_items,
            message=self.start_message
        )
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if exc_type is not None:
            await ProgressService.fail_task(self.task_id, str(exc_val))
            return False
        await ProgressService.complete_task(self.task_id)
        return True
    
    async def update(
        self,
        current: int,
        message: str = "",
        phase: str = "PROCESSING"
    ) -> ProgressData:
        return await ProgressService.update_progress(
            task_id=self.task_id,
            current_item=current,
            message=message,
            phase=phase
        )
