"""
グローバルエラーハンドラ

AppError と HTTPException の両方を統一フォーマットで処理する。
"""
import logging

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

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
