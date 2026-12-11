"""Safe, correlated diagnostics for ordinary drawing AI imports."""
import json
import logging
import re
from contextlib import contextmanager
from contextvars import ContextVar
from uuid import UUID, uuid4

_logger = logging.getLogger(__name__)
_task: ContextVar[str | None] = ContextVar("drawing_read_task", default=None)


@contextmanager
def reading_trace(task_id: str):
    token = _task.set(str(UUID(task_id)))
    try:
        yield
    finally:
        _task.reset(token)


def request_trace_id() -> str | None:
    return uuid4().hex if _task.get() is not None else None


def reading_event(event: str, *, task_id: str | None = None,
                  provider: str | None = None, credential_source: str | None = None,
                  request_id: str | None = None, attempt: int | None = None,
                  http_status: int | None = None, error_code: str | None = None,
                  reason: str | None = None, pages: int | None = None,
                  web: bool = False) -> None:
    active_id = task_id or _task.get()
    if active_id is None:
        return
    # No arbitrary metadata, URLs, filenames, prompts, keys or response text.
    if error_code and not re.fullmatch(r"E_[A-Z0-9_]{1,60}", error_code):
        error_code = "E_INTERNAL"
    fields = dict(task_id=str(UUID(active_id)), event=event, provider=provider,
                  credential_source=credential_source, request_id=request_id,
                  attempt=attempt, http_status=http_status, error_code=error_code,
                  reason=reason, pages=pages)
    # Uvicorn configures its own logger, not the root logger used by Celery.
    logger = logging.getLogger("uvicorn.error") if web else _logger
    logger.info("drawing_read %s", json.dumps({k: v for k, v in fields.items() if v is not None}, sort_keys=True))
