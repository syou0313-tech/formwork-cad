"""
セキュリティミドルウェア
"""
from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
import time
import logging

logger = logging.getLogger(__name__)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """セキュリティヘッダーを追加"""
    
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        
        # セキュリティヘッダー追加
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        
        return response


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    """リクエストログミドルウェア"""
    
    async def dispatch(self, request: Request, call_next):
        start_time = time.time()
        
        # リクエストログ
        logger.info(f"Request: {request.method} {request.url.path}")
        
        response = await call_next(request)
        
        # レスポンスログ
        process_time = time.time() - start_time
        logger.info(
            f"Response: {request.method} {request.url.path} "
            f"Status={response.status_code} Time={process_time:.3f}s"
        )
        
        return response


class RateLimitMiddleware(BaseHTTPMiddleware):
    """簡易レート制限"""
    
    def __init__(self, app, max_requests: int = 100):
        super().__init__(app)
        self.max_requests = max_requests
        self.requests = {}
    
    async def dispatch(self, request: Request, call_next):
        client_ip = request.client.host
        
        # IPごとのリクエスト数をカウント
        if client_ip not in self.requests:
            self.requests[client_ip] = 0
        
        self.requests[client_ip] += 1
        
        # 制限チェック (簡易版)
        if self.requests[client_ip] > self.max_requests:
            logger.warning(f"Rate limit exceeded for {client_ip}")
        
        response = await call_next(request)
        return response
