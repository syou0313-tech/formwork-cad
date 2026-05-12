from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

import time
from src.core.logger import setup_logging, get_logger
from src.core.exceptions import AppError
from src.core.error_handlers import (
    app_error_handler,
    http_exception_handler,
    unhandled_exception_handler,
)

from src.api import (
    admin,
    ai_agent_api,
    analysis,
    audit,
    auth,
    calculation,
    calculation_detail,
    calculation_stream,
    export,
    health,
    import_routes,
    invitations,
    master_data,
    # members, # unused import
    neuro_analysis,
    operation_log,
    organizations,
    projects,
    snapshots,
    spatial_calc,
)

# ロギング設定の初期化
setup_logging()
logger = get_logger(__name__)

# Rate Limiter設定（60回/分/IPアドレス）
limiter = Limiter(key_func=get_remote_address, default_limits=["60/minute"])

# App Setup
app = FastAPI(
    title="Formwork CAD API",
    description="Backend API for Formwork CAD System",
    version="1.0.0",
)

# Rate Limiter統合
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# 統一エラーハンドラ登録
app.add_exception_handler(AppError, app_error_handler)
app.add_exception_handler(HTTPException, http_exception_handler)
app.add_exception_handler(Exception, unhandled_exception_handler)


# CORS Middleware
origins = [
    "http://localhost:3000",
    "http://localhost:3001",
    "http://127.0.0.1:3000",
    "http://127.0.0.1:3001",
]

from src.config import settings as _settings

# ngrok用: 開発環境のみ許可（本番では無効）
_ngrok_regex = r"https://[a-z0-9\-]+\.ngrok-free\.app" if _settings.DEBUG else None

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_origin_regex=_ngrok_regex,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "X-Requested-With"],
)

@app.middleware("http")
async def log_requests(request: Request, call_next):
    start_time = time.time()
    
    # リクエスト情報のログ（デバッグレベルで詳細出力）
    logger.debug(f"Request started: {request.method} {request.url.path}", extra={
        "method": request.method,
        "path": request.url.path,
        "query_params": str(request.query_params),
        "client_ip": request.client.host if request.client else "unknown"
    })

    try:
        response = await call_next(request)
        process_time = (time.time() - start_time) * 1000
        
        # レスポンス情報のログ（INFOレベル）
        # ステータスコードに応じたログレベル調整も可能
        log_data = {
            "method": request.method,
            "path": request.url.path,
            "status_code": response.status_code,
            "process_time_ms": round(process_time, 2),
            "client_ip": request.client.host if request.client else "unknown"
        }
        
        logger.info(
            f"{request.method} {request.url.path} - {response.status_code} ({process_time:.2f}ms)", 
            extra=log_data
        )
        
        return response
    except Exception as e:
        process_time = (time.time() - start_time) * 1000
        logger.error(f"Request failed: {str(e)}", extra={
            "method": request.method,
            "path": request.url.path,
            "process_time_ms": round(process_time, 2),
            "error": str(e)
        }, exc_info=True)
        raise e

from fastapi.staticfiles import StaticFiles
import os

# Static Files (Uploads) - Use /app/uploads in Docker, ./uploads locally
uploads_dir = "/app/uploads" if os.path.exists("/app/uploads") else "./uploads"
if os.path.exists(uploads_dir):
    app.mount("/uploads", StaticFiles(directory=uploads_dir), name="uploads")

# API Routers
app.include_router(health.router, prefix="/api", tags=["Health"])
app.include_router(auth.router, prefix="/api", tags=["Auth"])
app.include_router(auth.router, prefix="/api/auth", tags=["Authentication"])
app.include_router(calculation.router, prefix="/api", tags=["Calculation"])
app.include_router(projects.router, prefix="/api/projects", tags=["Projects"])
app.include_router(calculation_stream.router, prefix="/api", tags=["Calculation Stream"])
app.include_router(export.router, prefix="/api", tags=["Export"])
app.include_router(analysis.router, prefix="/api/analysis", tags=["AI Analysis"])
app.include_router(snapshots.router, prefix="/api", tags=["Snapshots"])
app.include_router(spatial_calc.router, prefix="/api/spatial-calc", tags=["Spatial Calculation"])
app.include_router(master_data.router, prefix="/api", tags=["Master Data"])
app.include_router(
    neuro_analysis.router, prefix="/api/analysis/neuro-symbolic", tags=["Neuro-Symbolic AI"]
)
app.include_router(import_routes.router, prefix="/api", tags=["Import"])
app.include_router(invitations.router, prefix="/api/invitations", tags=["Invitations"])
app.include_router(organizations.router, prefix="/api/organizations", tags=["Organizations"])
app.include_router(admin.router, prefix="/api/admin", tags=["Admin Dashboard"])
app.include_router(operation_log.router, prefix="/api", tags=["Operation Log"])
app.include_router(ai_agent_api.router, prefix="/api", tags=["AI Agent"])
app.include_router(calculation_detail.router, prefix="/api", tags=["Calculation Detail"])
app.include_router(audit.router, prefix="/api/audit", tags=["Audit"])
# Fix: Include members router
from src.api import members
app.include_router(members.router, prefix="/api", tags=["Members"])

# Opening & Grid CRUD
from src.api import openings, grids
app.include_router(openings.router, prefix="/api", tags=["Openings"])
app.include_router(grids.router, prefix="/api", tags=["Grids"])


@app.get("/")
def read_root():
    return {"message": "Formwork CAD API is running"}

# Forced reload trigger

