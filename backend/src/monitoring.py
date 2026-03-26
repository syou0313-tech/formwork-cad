import time
from functools import wraps
from typing import Callable, Optional

from src.core.logger import get_logger

logger = get_logger("monitoring")

def monitor_execution_time(task_name: str = "task"):
    """
    関数の実行時間を計測し、ログ出力するためのデコレータ
    
    Args:
        task_name: タスク識別名
    """
    def decorator(func: Callable):
        @wraps(func)
        async def async_wrapper(*args, **kwargs):
            start_time = time.time()
            try:
                result = await func(*args, **kwargs)
                duration_ms = (time.time() - start_time) * 1000
                logger.info(f"Task completed: {task_name}", extra={
                    "event": "task_completed",
                    "task_name": task_name,
                    "duration_ms": round(duration_ms, 2),
                    "status": "success"
                })
                return result
            except Exception as e:
                duration_ms = (time.time() - start_time) * 1000
                logger.error(f"Task failed: {task_name}", extra={
                    "event": "task_failed",
                    "task_name": task_name,
                    "duration_ms": round(duration_ms, 2),
                    "status": "error",
                    "error": str(e)
                })
                raise e

        @wraps(func)
        def sync_wrapper(*args, **kwargs):
            start_time = time.time()
            try:
                result = func(*args, **kwargs)
                duration_ms = (time.time() - start_time) * 1000
                logger.info(f"Task completed: {task_name}", extra={
                    "event": "task_completed",
                    "task_name": task_name,
                    "duration_ms": round(duration_ms, 2),
                    "status": "success"
                })
                return result
            except Exception as e:
                duration_ms = (time.time() - start_time) * 1000
                logger.error(f"Task failed: {task_name}", extra={
                    "event": "task_failed",
                    "task_name": task_name,
                    "duration_ms": round(duration_ms, 2),
                    "status": "error",
                    "error": str(e)
                })
                raise e

        import inspect
        if inspect.iscoroutinefunction(func):
            return async_wrapper
        else:
            return sync_wrapper
    return decorator

class PerformanceMonitor:
    """
    任意のコードブロックのパフォーマンスを計測するコンテキストマネージャ
    """
    def __init__(self, operation_name: str, extra_tags: Optional[dict] = None):
        self.operation_name = operation_name
        self.extra_tags = extra_tags or {}
        self.start_time = 0.0

    def __enter__(self):
        self.start_time = time.time()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        duration_ms = (time.time() - self.start_time) * 1000
        status = "error" if exc_type else "success"
        
        log_data = {
            "event": "operation_profile",
            "operation": self.operation_name,
            "duration_ms": round(duration_ms, 2),
            "status": status,
            **self.extra_tags
        }
        
        if exc_type:
            log_data["error"] = str(exc_val)
            logger.error(f"Operation failed: {self.operation_name}", extra=log_data)
        else:
            logger.info(f"Operation completed: {self.operation_name}", extra=log_data)
