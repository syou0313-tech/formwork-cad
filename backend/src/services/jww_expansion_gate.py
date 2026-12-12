"""JWWの検証と描画が、同じホスト上で同時に図形を展開しないようにする。"""
from __future__ import annotations

import errno
import logging
import os
import threading
import time
from contextlib import ExitStack, contextmanager
from typing import Iterator

from src.core.exceptions import ServiceUnavailableError

try:
    import fcntl
except ImportError:  # Windows 等の単体利用
    fcntl = None

logger = logging.getLogger(__name__)
WAIT_SECONDS = 90.0
_local = threading.Lock()


def _reset_after_fork() -> None:
    # 親の別スレッドが取ったロックを子プロセスは解放できない。親子間は flock で待つ。
    global _local
    _local = threading.Lock()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_reset_after_fork)


def _directory() -> str:
    # drawing_service._upload_root と同じ配置。開発用の初回保存前や単体実行では作業ディレクトリを使う。
    if os.path.isdir("/app/uploads"):
        return "/app/uploads"
    return "./uploads" if os.path.isdir("./uploads") else "."


def _busy() -> ServiceUnavailableError:
    return ServiceUnavailableError(
        "別のJWW図面を処理しています。しばらく待ってからやり直してください。",
        details={"stage": "jww_expansion_wait"},
    )


def _lock_directory(stack: ExitStack, deadline: float) -> None:
    if not hasattr(fcntl, "flock") or not hasattr(os, "O_DIRECTORY"):
        return
    # Linux の flock は読み取り専用で開いたディレクトリ自体をロックできる。
    # 共有ボリュームにファイルを作らず、プロセス終了時にも OS が解放する。
    try:
        fd = os.open(_directory(), os.O_RDONLY | os.O_DIRECTORY)
    except (PermissionError, FileNotFoundError):
        logger.warning("JWWの共有場所を開けないため、同時展開をプロセス内で制限します")
        return
    except OSError as error:
        raise ServiceUnavailableError("JWWの展開準備ができません。時間をおいて再試行してください。") from error
    stack.callback(os.close, fd)
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            if error.errno in (errno.ENOSYS, errno.EOPNOTSUPP, errno.EINVAL, errno.EBADF, errno.EROFS, errno.EPERM):
                logger.warning("共有場所のロックが使えないため、JWWの同時展開をプロセス内で制限します")
                return
            if error.errno not in (errno.EAGAIN, errno.EWOULDBLOCK, errno.EACCES, errno.EINTR):
                raise ServiceUnavailableError("JWWの展開準備ができません。時間をおいて再試行してください。") from error
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise _busy() from None
            time.sleep(min(remaining, 0.1))
        else:
            stack.callback(fcntl.flock, fd, fcntl.LOCK_UN)
            return


@contextmanager
def expansion_slot() -> Iterator[None]:
    """展開数は元のファイルサイズでは判定できないため、解析開始から描画終了まで1枚ずつ扱う。"""
    deadline = time.monotonic() + WAIT_SECONDS
    with ExitStack() as stack:
        if not _local.acquire(timeout=WAIT_SECONDS):
            raise _busy()
        stack.callback(_local.release)
        _lock_directory(stack, deadline)
        yield
