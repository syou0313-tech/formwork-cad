"""
統一エラーハンドリング

全APIで一貫したエラーレスポンス形式を提供する。
既存の HTTPException との共存を維持しつつ段階的に移行。
"""
from typing import Any


class AppError(Exception):
    """アプリケーションエラー基底クラス"""

    def __init__(
        self,
        message: str,
        code: str = "INTERNAL_ERROR",
        status_code: int = 500,
        details: dict[str, Any] | None = None,
    ):
        self.message = message
        self.code = code
        self.status_code = status_code
        self.details = details or {}
        super().__init__(message)


class NotFoundError(AppError):
    """リソースが見つからない"""

    def __init__(self, message: str = "リソースが見つかりません", details: dict[str, Any] | None = None):
        super().__init__(message=message, code="NOT_FOUND", status_code=404, details=details)


class ForbiddenError(AppError):
    """権限不足"""

    def __init__(self, message: str = "この操作を実行する権限がありません", details: dict[str, Any] | None = None):
        super().__init__(message=message, code="FORBIDDEN", status_code=403, details=details)


class ValidationError(AppError):
    """バリデーションエラー"""

    def __init__(self, message: str = "入力値が不正です", details: dict[str, Any] | None = None):
        super().__init__(message=message, code="VALIDATION_ERROR", status_code=422, details=details)


class ConflictError(AppError):
    """競合エラー"""

    def __init__(self, message: str = "リソースが競合しています", details: dict[str, Any] | None = None):
        super().__init__(message=message, code="CONFLICT", status_code=409, details=details)


class InternalError(AppError):
    """内部エラー"""

    def __init__(self, message: str = "内部エラーが発生しました", details: dict[str, Any] | None = None):
        super().__init__(message=message, code="INTERNAL_ERROR", status_code=500, details=details)


class ServiceUnavailableError(AppError):
    """サーバー側の依存機能を一時的に利用できない → 503"""

    def __init__(
        self,
        message: str = "この機能を現在利用できません。サーバー管理者に連絡してください",
        details: dict[str, Any] | None = None,
    ):
        super().__init__(
            message=message,
            code="SERVICE_UNAVAILABLE",
            status_code=503,
            details=details,
        )


class CalculationError(AppError):
    """積算計算失敗（部材データ不正・計算ロジックエラー）→ 500"""

    def __init__(self, message: str = "積算計算中にエラーが発生しました", details: dict[str, Any] | None = None):
        super().__init__(message=message, code="CALCULATION_ERROR", status_code=500, details=details)


class QuotaExceededError(AppError):
    """テナント利用上限超過 → 429"""

    def __init__(self, message: str = "利用上限に達しました。プランのアップグレードをご検討ください", details: dict[str, Any] | None = None):
        super().__init__(message=message, code="QUOTA_EXCEEDED", status_code=429, details=details)
