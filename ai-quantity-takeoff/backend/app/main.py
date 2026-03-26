from fastapi import FastAPI, File, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from app.api import feedback, projects, export, estimation, erp, drawings, master_data, spatial, members, manual_input, bulk_update, specs, zones, validation, calibration, vectors, geometric_diff, ai_detection, pages, drawing_master, calculation_diff, drawing_integration
from app.api.routers import member_master, slab_step, formwork
from app.services.llm_engine import analyze_image_with_gemini
from app.services.geo_calc import calculate_quantities
from app.db.database import engine, Base
# Import models to register them with Base.metadata
from app.models.spatial import SpatialColumn, SpatialBeam, SpatialWall, SpatialSlab, DrawingGridMaster, DrawingScaleMaster, MemberPlacementMaster
import os
from app.core.error_handlers import register_error_handlers

app = FastAPI(
    title="AI Quantity Takeoff API",
    description="""
    ## Neuro-Symbolic AI積算システム
    
    型枠積算の自動化を実現するAI積算システムのバックエンドAPI
    
    ### 主要機能
    
    * **Phase 1**: 仕様書Agent - 型枠仕様の自動抽出
    * **Phase 2**: 打設区画認識 - PostGIS空間分割
    * **Phase 3**: Neuro-Symbolic Feedback Loop - AI自己検証
    
    ### 技術スタック
    
    * FastAPI
    * PostgreSQL + PostGIS
    * Google Gemini AI
    """,
    version="1.0.0",
    contact={
        "name": "AI Quantity Takeoff Team",
        "email": "support@example.com"
    },
    license_info={
        "name": "MIT"
    }
)

# エラーハンドラー登録
register_error_handlers(app)

# @app.on_event("startup")
# async def startup_event():
#     """Initialize database tables on startup"""
#     async with engine.begin() as conn:
#         # Create all tables defined in Base.metadata
#         await conn.run_sync(Base.metadata.create_all)
#     print("✅ Database tables initialized")

# CORS設定を環境変数から読み込み
cors_origins_str = os.getenv(
    "CORS_ORIGINS",
    "http://localhost:3000,http://127.0.0.1:3000,http://localhost:8085,http://127.0.0.1:8085"
)
cors_origins = [origin.strip() for origin in cors_origins_str.split(",")]

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.middleware("http")
async def add_charset_middleware(request, call_next):
    response = await call_next(request)
    if response.headers.get("content-type") == "application/json":
        response.headers["content-type"] = "application/json; charset=utf-8"
    
    # StaticFiles (画像) へのCORSヘッダー追加
    if request.url.path.startswith("/uploads/"):
        origin = request.headers.get("origin")
        if origin:
            response.headers["Access-Control-Allow-Origin"] = origin
        else:
            response.headers["Access-Control-Allow-Origin"] = "*"
            
    return response

# Static files for uploaded drawings
os.makedirs("uploads", exist_ok=True)
app.mount("/uploads", StaticFiles(directory="uploads"), name="uploads")

# 🔴 Step 2: 隔離エンドポイント（DB非依存）
@app.get("/api/health-check-isolated")
async def health_check_isolated():
    """
    データベース接続を一切使用しない隔離エンドポイント
    
    目的: ネットワーク/Uvicorn層の問題とDB層の問題を切り分ける
    - このエンドポイントが応答する → Uvicornは正常、問題はDB接続
    - このエンドポイントも応答しない → Docker/ネットワークの問題
    """
    return {"status": "ok", "mode": "isolated", "message": "DB非依存テスト成功"}

# Include routers
app.include_router(feedback.router, prefix="/api/feedback", tags=["feedback"])
app.include_router(projects.router, prefix="/api/projects", tags=["projects"])
app.include_router(export.router, prefix="/api/export", tags=["export"])
app.include_router(estimation.router, prefix="/api/estimation", tags=["estimation"])
app.include_router(erp.router, prefix="/api/erp", tags=["erp"])
app.include_router(drawings.router, prefix="/api", tags=["drawings"])
app.include_router(master_data.router, prefix="/api/master-data", tags=["master-data"])

app.include_router(spatial.router)  # 空間データAPI（プレフィックスはルーター内で定義済み）
app.include_router(members.router)  # 手動入力API
app.include_router(manual_input.router, prefix="/api", tags=["manual-input"])  # 手動入力API
app.include_router(bulk_update.router, prefix="/api", tags=["bulk-update"])  # 一括更新API
app.include_router(specs.router, prefix="/api", tags=["specs"])  # 仕様書抽出API
app.include_router(zones.router, prefix="/api", tags=["zones"])  # 打設区画API
app.include_router(validation.router, prefix="/api", tags=["validation"])  # 幾何学的検証API
app.include_router(calibration.router, prefix="/api", tags=["calibration"])  # 座標キャリブレーションAPI
app.include_router(vectors.router, prefix="/api", tags=["vectors"])  # ベクター抽出API
app.include_router(geometric_diff.router, prefix="/api", tags=["geometric-diff"])  # 幾何学的差分検出API
app.include_router(ai_detection.router)  # AI検出API（プレフィックスはルーター内で定義済み）
app.include_router(pages.router)  # ページ選択API（プレフィックスはルーター内で定義済み）
app.include_router(drawing_master.router, prefix="/api", tags=["drawing-master"])  # 図面マスタAPI
app.include_router(calculation_diff.router, prefix="/api", tags=["calculation-diff"])  # 計算差異検出API
app.include_router(drawing_integration.router, prefix="/api", tags=["drawing-integration"])  # 図面間統合API
app.include_router(member_master.router, prefix="/api", tags=["member-master"])  # 部材マスターAPI
app.include_router(slab_step.router, prefix="/api/slab-steps", tags=["slab-steps"])
app.include_router(formwork.router)  # 型枠積算API（DBベース計算）

# 🏗️ Architecture Migration Prototype
from app.routers import spatial_calculation
app.include_router(spatial_calculation.router, prefix="/api/spatial-calc", tags=["spatial-calculation"])

# Graph API (Spatial Graph)
from app.api.endpoints import spatial_graph
app.include_router(spatial_graph.router, prefix="/api", tags=["spatial-graph"])

# 🟢 New Architecture: Clean Architecture Domain Routers
from src.adapters.controllers import spatial_controller
app.include_router(spatial_controller.router, prefix="/api", tags=["geometry-v2"])

@app.get("/")
def read_root():
    return {"status": "ok", "service": "AI Quantity Takeoff"}

@app.post("/api/analyze")
async def analyze_blueprint(file: UploadFile = File(...)):
    """Analyze uploaded blueprint and return quantity takeoff"""
    # Save uploaded file temporarily
    file_path = f"/tmp/{file.filename}"
    with open(file_path, "wb") as f:
        f.write(await file.read())
    
    # AI Analysis
    ai_result = analyze_image_with_gemini(file_path)
    
    # Handle Skipped Pages (e.g. Specification)
    if ai_result.metadata and ai_result.metadata.get("skipped"):
        return {
            "visual_data": ai_result.dict(),
            "estimations": []
        }
    
    # Geometric Calculation
    quantities = calculate_quantities(ai_result)
    
    return {
        "visual_data": ai_result.dict(),
        "estimations": quantities
    }
