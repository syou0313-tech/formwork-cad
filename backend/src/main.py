from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from starlette.exceptions import HTTPException

from src.core.rate_limit import limiter
from src.config import settings as _settings

import time
from src.core.logger import setup_logging, get_logger
from src.core.exceptions import AppError
from src.core.error_handlers import (
    app_error_handler,
    db_api_error_handler,
    http_exception_handler,
    pool_timeout_handler,
    rate_limit_handler,
    unhandled_exception_handler,
    validation_exception_handler,
)

from src.api import reading_v2_pilot
from src.api import (
    admin,
    ai_agent_api,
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
    operation_log,
    organizations,
    projects,
    snapshots,
    spatial_calc,
)

# ロギング設定の初期化
setup_logging()
logger = get_logger(__name__)

SECURITY_HEADERS = {
    # 公開のこのホストだけに適用する。HTTP のローカル接続はリダイレクトしない。
    "Strict-Transport-Security": "max-age=31536000",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
}


def secure_response(response: Response) -> Response:
    for name, value in SECURITY_HEADERS.items():
        response.headers[name] = value
    if "x-powered-by" in response.headers:
        del response.headers["x-powered-by"]
    return response


async def secure_unhandled_exception_handler(request: Request, exc: Exception):
    # 予期しない 500 は HTTP ミドルウェアの外側で作られるので、ここでも付ける。
    return secure_response(await unhandled_exception_handler(request, exc))


# App Setup
app = FastAPI(
    title="Formwork CAD API",
    description="Backend API for Formwork CAD System",
    version="1.0.0",
    docs_url="/docs" if _settings.DEBUG else None,
    openapi_url="/openapi.json" if _settings.DEBUG else None,
    redoc_url="/redoc" if _settings.DEBUG else None,
)

# Rate Limiter統合（src/core/rate_limit.py で一元管理）
# 旧実装は SlowAPIMiddleware 未登録で default_limits が一度も適用されていなかった
# （2026-06-11 セキュリティ第2弾で是正）
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, rate_limit_handler)
app.add_middleware(SlowAPIMiddleware)

# 統一エラーハンドラ登録
app.add_exception_handler(AppError, app_error_handler)
# Starlette の HTTPException で登録する（FastAPI の例外も含む。経路なしの 404・405 はこちらだけを通る）
app.add_exception_handler(HTTPException, http_exception_handler)
app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.add_exception_handler(DBAPIError, db_api_error_handler)
app.add_exception_handler(PoolTimeoutError, pool_timeout_handler)
app.add_exception_handler(Exception, secure_unhandled_exception_handler)


# CORS Middleware
origins = [origin.strip() for origin in _settings.CORS_ORIGINS.split(",") if origin.strip()]
if _settings.DEBUG:
    # 開発で使ってきた入口は保つ。本番では設定した配信元だけに限定する。
    origins = list(dict.fromkeys(origins + [
        "http://localhost:3000", "http://localhost:3001",
        "http://127.0.0.1:3000", "http://127.0.0.1:3001",
    ]))

# ngrok用: 開発環境のみ許可（本番では無効）。
# 実トンネルは .ngrok-free.dev を払い出す（旧 .app のみの正規表現は実環境に不一致・2026-07-28 是正）
_ngrok_regex = r"https://[a-z0-9\-]+\.ngrok-free\.(app|dev)" if _settings.DEBUG else None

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
        
        # CORS の事前確認・通常のエラー・ストリームもこの経路を通る。
        # 応答本文や複数の Set-Cookie を作り直さず、対象ヘッダだけを更新する。
        return secure_response(response)
    except Exception as e:
        process_time = (time.time() - start_time) * 1000
        logger.error(f"Request failed: {str(e)}", extra={
            "method": request.method,
            "path": request.url.path,
            "process_time_ms": round(process_time, 2),
            "error": str(e)
        }, exc_info=True)
        raise e

# 2026-07-28 フェーズ2-2: /uploads の StaticFiles 無認証マウントを撤去。
# 顧客の機密図面（保管図面・取込一時ファイル）が ngrok 経由でも素通しだった。
# 図面へのアクセスは認証付き API（drawings.py）のみとする

# API Routers
app.include_router(health.router, prefix="/api", tags=["Health"])
# auth は /api/auth のみ（旧 /api 二重マウントは /api/login 等の未使用別名を作るだけだった）
app.include_router(auth.router, prefix="/api/auth", tags=["Authentication"])
app.include_router(calculation.router, prefix="/api", tags=["Calculation"])
app.include_router(projects.router, prefix="/api/projects", tags=["Projects"])
app.include_router(calculation_stream.router, prefix="/api", tags=["Calculation Stream"])
app.include_router(export.router, prefix="/api", tags=["Export"])
# /api/analysis（プロトタイプ解析・表示専用）は 2026-06-11 パイプライン整理で撤去。
# AI 取込の正典経路は /api/projects/{id}/floors/{id}/import/ai（import_routes）
app.include_router(snapshots.router, prefix="/api", tags=["Snapshots"])
app.include_router(spatial_calc.router, prefix="/api/spatial-calc", tags=["Spatial Calculation"])
app.include_router(master_data.router, prefix="/api", tags=["Master Data"])
app.include_router(import_routes.router, prefix="/api", tags=["Import"])
app.include_router(reading_v2_pilot.router, prefix="/api", tags=["Development"])
# 新しい読み取りの結果の表示（開発用に指定した案件だけ・T-V2-VIEW2）
from src.api import reading_v2_view
app.include_router(reading_v2_view.router, prefix="/api", tags=["Development"])

# 積算準備チェックリスト（WS-F・2026-07-31: 足りない物を人間に促す）
from src.api import readiness
app.include_router(readiness.router, prefix="/api", tags=["Readiness"])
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

# Floor CRUD（2026-07-28 フェーズ1-1: 階の追加・複製・更新・削除）
from src.api import floors
app.include_router(floors.router, prefix="/api", tags=["Floors"])

# 部材符号表（2026-07-28 フェーズ1-2: AI 2段階読み取りの第1段）
from src.api import member_schedules
app.include_router(member_schedules.router, prefix="/api", tags=["Member Schedules"])

# 図面保管（2026-07-28 フェーズ1-3: 大容量PDFの一回アップロード・再利用）
from src.api import drawings
app.include_router(drawings.router, prefix="/api", tags=["Drawings"])

# 実績照合（2026-07-29 フェーズ3-1: ±3% 判定の実測手段）
from src.api import accuracy
app.include_router(accuracy.router, prefix="/api", tags=["Accuracy"])

# 補助項目の上書き（2026-08-03 段階3-3: 自動算出値を人が直せるようにする）
from src.api import auxiliary_items
app.include_router(auxiliary_items.router, prefix="/api", tags=["Auxiliary Items"])

# 寸法オラクル照合（2026-08-06 S7: CAD文字要素と入力スパンの突合・誤読候補の検出）
from src.api import dimension_oracle
app.include_router(dimension_oracle.router, prefix="/api", tags=["Dimension Oracle"])

# AI の読み取りが使えるかの状態（取込の入口と管理画面が読む）
from src.api import ai_status
app.include_router(ai_status.router, prefix="/api", tags=["AI Status"])
from src.api import reading_review
app.include_router(reading_review.router, prefix="/api", tags=["Reading Review"])
from src.api import local_trial
app.include_router(local_trial.router, prefix="/api", tags=["Local Trial"])

# 型枠の区分（面ごと）の一覧と決まり（2026-11-11）
from src.api import face_classes
app.include_router(face_classes.router, prefix="/api", tags=["Face Classes"])

# 見張り（見落としの疑い）と人の答え（2026-11-12・計画の追記 9）
from src.api import watch
app.include_router(watch.router, prefix="/api", tags=["Watch"])
from src.api import confirmations as confirmations_api
app.include_router(confirmations_api.router, prefix="/api", tags=["Confirmations"])
# 工区（施工の範囲・2026-11-29 板 T-K0）
from src.api import work_zones as work_zones_api
app.include_router(work_zones_api.router, prefix="/api", tags=["Work Zones"])
from src.api import wall_answers as wall_answers_api
app.include_router(wall_answers_api.router, prefix="/api", tags=["Walls"])

# 部材の値の出どころ（読むだけ・2026-11-24・根拠の計画の段 1）
from src.api import value_sources
app.include_router(value_sources.router, prefix="/api", tags=["Value Sources"])

# 案内のチャット（製品の使い方を答える窓・2026-12-04）
from src.api import support_chat
app.include_router(support_chat.router, prefix="/api", tags=["Support Chat"])


@app.get("/")
def read_root():
    return {"message": "Formwork CAD API is running"}

# Forced reload trigger

