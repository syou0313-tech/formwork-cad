"""
グローバルエラーハンドラー

全APIエンドポイントのエラーを統一的に処理
"""

from fastapi import Request, status
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from sqlalchemy.exc import SQLAlchemyError
import traceback
import logging

# ロガー設定
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

async def validation_exception_handler(request: Request, exc: RequestValidationError):
    """
    バリデーションエラーハンドラー
    
    422 Unprocessable Entity
    """
    from app.schemas.base import serialize_bytes
    
    # エラー詳細をJSON化可能な形式に変換（bytes型を文字列に変換）
    def sanitize_error_detail(errors):
        """エラー詳細からbytes型を除去してJSON化可能にする"""
        sanitized = []
        for error in errors:
            sanitized_error = {}
            for key, value in error.items():
                if isinstance(value, bytes):
                    sanitized_error[key] = serialize_bytes(value)
                elif isinstance(value, list):
                    sanitized_error[key] = [
                        serialize_bytes(v) if isinstance(v, bytes) else v
                        for v in value
                    ]
                else:
                    sanitized_error[key] = value
            sanitized.append(sanitized_error)
        return sanitized
    
    errors = exc.errors()
    sanitized_errors = sanitize_error_detail(errors)
    
    logger.warning(f"Validation error: {sanitized_errors}")
    
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={
            "error": "Validation Error",
            "detail": sanitized_errors,
            "path": str(request.url)
        }
    )

async def sqlalchemy_exception_handler(request: Request, exc: SQLAlchemyError):
    """
    データベースエラーハンドラー
    
    500 Internal Server Error
    """
    logger.error(f"Database error: {str(exc)}")
    logger.error(traceback.format_exc())
    
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "error": "Database Error",
            "detail": "データベースエラーが発生しました。管理者に連絡してください。",
            "path": str(request.url)
        }
    )

async def general_exception_handler(request: Request, exc: Exception):
    """
    一般的なエラーハンドラー
    
    500 Internal Server Error
    """
    logger.error(f"Unexpected error: {str(exc)}")
    logger.error(traceback.format_exc())
    
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "error": "Internal Server Error",
            "detail": str(exc),
            "path": str(request.url)
        }
    )

def register_error_handlers(app):
    """
    エラーハンドラーを登録
    
    Args:
        app: FastAPIアプリケーション
    """
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.add_exception_handler(SQLAlchemyError, sqlalchemy_exception_handler)
    app.add_exception_handler(Exception, general_exception_handler)
    
    logger.info("Error handlers registered")
