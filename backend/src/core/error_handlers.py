"""
グローバルエラーハンドラ

AppError と HTTPException の両方を統一フォーマットで処理する。
"""
import logging

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from .exceptions import AppError

logger = logging.getLogger(__name__)


async def app_error_handler(_request: Request, exc: AppError) -> JSONResponse:
    """AppError 系の統一ハンドラ"""
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": {
                "code": exc.code,
                "message": exc.message,
                "details": exc.details,
            }
        },
    )


async def http_exception_handler(_request: Request, exc: HTTPException) -> JSONResponse:
    """既存 HTTPException を統一フォーマットに変換"""
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": {
                "code": _status_to_code(exc.status_code),
                "message": str(exc.detail),
                "details": {},
            }
        },
    )


async def unhandled_exception_handler(_request: Request, exc: Exception) -> JSONResponse:
    """予期しない例外のキャッチオール"""
    logger.error(f"Unhandled exception: {exc}", exc_info=True)
    return JSONResponse(
        status_code=500,
        content={
            "error": {
                "code": "INTERNAL_ERROR",
                "message": "内部エラーが発生しました",
                "details": {},
            }
        },
    )


# 40001 serialization_failure / 40P01 deadlock_detected / 55P03 lock_not_available
_CONCURRENT_SQLSTATES = ("40001", "40P01", "55P03")
_QUERY_CANCELED_SQLSTATE = "57014"  # statement_timeout（db/session.py）


def _sqlstate(exc: DBAPIError) -> str | None:
    original = exc.orig
    return getattr(original, "sqlstate", None) or getattr(original, "pgcode", None)


def is_concurrent_db_error(exc: BaseException) -> bool:
    """別の操作と重なった DB エラーか（画面を読み直せば再試行できる）"""
    return isinstance(exc, DBAPIError) and _sqlstate(exc) in _CONCURRENT_SQLSTATES


async def db_api_error_handler(request: Request, exc: DBAPIError) -> JSONResponse:
    """DB の競合は 409。個別の文言を持つ経路は内側で先に翻訳している。"""
    if _sqlstate(exc) == _QUERY_CANCELED_SQLSTATE:
        logger.error("DB の時間制限で中断: %s %s", request.method, request.url.path)
        return JSONResponse(
            status_code=503,
            content={
                "error": {
                    "code": "SERVICE_UNAVAILABLE",
                    "message": "処理に時間がかかりすぎたため中断しました。少し待ってから再度お試しください",
                    "details": {},
                }
            },
        )
    if not is_concurrent_db_error(exc):
        return await unhandled_exception_handler(request, exc)
    logger.warning("DB の競合: %s %s sqlstate=%s", request.method, request.url.path, _sqlstate(exc))
    return JSONResponse(
        status_code=409,
        content={
            "error": {
                "code": "CONFLICT",
                # 複数回 commit する経路があるので「何も変わっていない」とは書かない
                "message": "別の操作と重なったため、この操作は完了しませんでした。画面を読み直してから再度お試しください",
                "details": {},
            }
        },
    )


async def pool_timeout_handler(request: Request, exc: PoolTimeoutError) -> JSONResponse:
    """接続待ちの時間切れは 503。生存確認と同じく内部の文言は返さない。"""
    logger.error("DB 接続の待ち時間切れ: %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=503,
        headers={"Retry-After": "10"},
        content={
            "error": {
                "code": "SERVICE_UNAVAILABLE",
                "message": "混み合っています。少し待ってから再度お試しください",
                "details": {},
            }
        },
    )


def _status_to_code(status_code: int) -> str:
    """HTTPステータスコードからエラーコードへ変換"""
    mapping = {
        400: "BAD_REQUEST",
        401: "UNAUTHORIZED",
        403: "FORBIDDEN",
        404: "NOT_FOUND",
        409: "CONFLICT",
        422: "VALIDATION_ERROR",
        429: "RATE_LIMITED",
    }
    return mapping.get(status_code, "INTERNAL_ERROR")
