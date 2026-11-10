"""
グローバルエラーハンドラ

AppError・HTTPException・入力検査の失敗・回数制限を、すべて統一フォーマット
{"error": {"code", "message", "details"}} で返す。message は利用者に見せる日本語。
"""
import logging

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded
from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from starlette.exceptions import HTTPException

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
    """HTTPException を統一フォーマットに変換（Starlette の 404・405 も通る）"""
    return JSONResponse(
        status_code=exc.status_code,
        headers=getattr(exc, "headers", None),
        content={
            "error": {
                "code": _status_to_code(exc.status_code),
                "message": str(exc.detail),
                "details": {},
            }
        },
    )


# 入力検査の失敗で画面に出す項目名。未登録は「入力項目」とし、英語名を出さない
_FIELD_LABELS = {
    "email": "メールアドレス",
    "password": "パスワード",
    "current_password": "現在のパスワード",
    "full_name": "氏名",
    "name": "名称",
    "role": "役割",
    "width": "幅",
    "height": "高さ",
    "depth": "奥行き",
    "type": "種別",
    "page": "ページ番号",
    "mode": "取込方法",
    "settings": "案件の設定",
}
_LOCATION_PARTS = {"body", "query", "path", "header", "cookie"}
_RANGE_ERROR_TYPES = {"greater_than", "greater_than_equal", "less_than", "less_than_equal"}
_CHOICE_ERROR_TYPES = {"literal_error", "enum", "string_pattern_mismatch"}
_VALUE_ERROR_PREFIX = "Value error, "
_REASON_INVALID_FORMAT = "形式が正しくありません"


def _contains_japanese(text: str) -> bool:
    return any(
        "\u3040" <= ch <= "\u30ff" or "\u4e00" <= ch <= "\u9fff" for ch in text
    )


def _validation_reason(error: dict) -> str:
    error_type = str(error.get("type", ""))
    if error_type == "missing":
        return "入力してください"
    if error_type in _RANGE_ERROR_TYPES:
        return "範囲外です"
    if error_type in ("string_too_short", "string_too_long"):
        return "文字数を確認してください"
    if error_type in ("too_short", "too_long"):
        return "件数を確認してください"
    if error_type in _CHOICE_ERROR_TYPES:
        return "選択肢または形式を確認してください"
    if error_type == "value_error":
        message = str(error.get("msg", "")).removeprefix(_VALUE_ERROR_PREFIX)
        if _contains_japanese(message):
            return message
    return _REASON_INVALID_FORMAT


async def validation_exception_handler(
    _request: Request, exc: RequestValidationError,
) -> JSONResponse:
    """入力検査の失敗を日本語で返す。

    input と ctx は返さない（既定の応答は送信されたパスワードを含み得る）。
    """
    errors = []
    for error in exc.errors():
        names = [
            part for part in error.get("loc", ())
            if isinstance(part, str) and part not in _LOCATION_PARTS
        ]
        field = names[-1] if names else ""
        errors.append({
            "field": field,
            "label": _FIELD_LABELS.get(field, "入力項目"),
            "reason": _validation_reason(error),
        })

    message = "入力内容を確認してください"
    if errors:
        message += f": {errors[0]['label']}: {errors[0]['reason']}"
        if len(errors) > 1:
            message += f"（ほか {len(errors) - 1} 件）"

    return JSONResponse(
        status_code=422,
        content={
            "error": {
                "code": "VALIDATION_ERROR",
                "message": message,
                "details": {"errors": errors},
            }
        },
    )


def rate_limit_handler(request: Request, _exc: RateLimitExceeded) -> JSONResponse:
    """回数制限を統一フォーマットで返す。制限はすべて分単位（core/rate_limit.py）。

    普通の def にする: SlowAPIMiddleware は同期で呼び、非同期の処理は
    slowapi 既定の英語応答へ差し替える（slowapi/middleware.py の sync_check_limits）。
    """
    response = JSONResponse(
        status_code=429,
        content={
            "error": {
                "code": "RATE_LIMITED",
                "message": "操作の回数が上限に達しました。1 分ほど待ってからもう一度お試しください。",
                "details": {},
            }
        },
    )
    return request.app.state.limiter._inject_headers(response, request.state.view_rate_limit)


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
        405: "METHOD_NOT_ALLOWED",
        409: "CONFLICT",
        422: "VALIDATION_ERROR",
        429: "RATE_LIMITED",
        503: "SERVICE_UNAVAILABLE",
    }
    return mapping.get(status_code, "INTERNAL_ERROR")
