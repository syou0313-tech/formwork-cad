"""
型枠工事積算システム - メインアプリケーション
"""
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError
import os
import sys

# プロジェクトルートをPythonパスに追加
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from src.db import models
from src.db.database import engine
from src.core.config import settings
from src.core.error_handlers import (
    http_exception_handler,
    validation_exception_handler,
    global_exception_handler
)

# データベーステーブル作成
models.Base.metadata.create_all(bind=engine)

# 簡易マイグレーション (Phase 17: 在庫カラム追加)
from sqlalchemy import inspect, text
try:
    with engine.connect() as connection:
        inspector = inspect(engine)
        columns = [c['name'] for c in inspector.get_columns('materials')]
        if 'stock_quantity' not in columns:
            print("MIGRATION: Adding stock_quantity column to materials table...")
            connection.execute(text("ALTER TABLE materials ADD COLUMN stock_quantity NUMERIC(10, 2) DEFAULT 0.00 NOT NULL"))
            connection.commit()
            print("MIGRATION: Success (materials)!")
            
        # estimation_items migration (Phase 18)
        item_columns = [c['name'] for c in inspector.get_columns('estimation_items')]
        if 'stock_allocated' not in item_columns:
            print("MIGRATION: Adding columns to estimation_items table...")
            connection.execute(text("ALTER TABLE estimation_items ADD COLUMN stock_allocated NUMERIC(10, 2) DEFAULT 0.00"))
            connection.execute(text("ALTER TABLE estimation_items ADD COLUMN purchase_required NUMERIC(10, 2) DEFAULT 0.00"))
            connection.commit()
            print("MIGRATION: Success (estimation_items)!")
            
except Exception as e:
    print(f"MIGRATION ERROR: {e}")

# FastAPIアプリケーションの初期化
app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="型枠工事積算の積算業務を効率化するWebベースのソフトウェアシステム",
    debug=settings.debug
)

# エラーハンドラー登録
app.add_exception_handler(HTTPException, http_exception_handler)
app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.add_exception_handler(Exception, global_exception_handler)

# セキュリティミドルウェア登録
from src.core.middleware import SecurityHeadersMiddleware, RequestLoggingMiddleware
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(RequestLoggingMiddleware)

# 静的ファイルの提供 (フロントエンド)
# プロジェクトのルートディレクトリを確実に取得
# src/main.py から見て2つ上がルート (c:\Users\syou\formwork_estimation_system)
CURRENT_FILE = os.path.abspath(__file__)
SRC_DIR = os.path.dirname(CURRENT_FILE)
PROJECT_ROOT = os.path.dirname(SRC_DIR)
FRONTEND_DIR = os.path.join(PROJECT_ROOT, "frontend")

print(f"DEBUG: Current File: {CURRENT_FILE}")
print(f"DEBUG: Project Root: {PROJECT_ROOT}")
print(f"DEBUG: Frontend Directory: {FRONTEND_DIR}")
print(f"DEBUG: Frontend Exists: {os.path.exists(FRONTEND_DIR)}")

if os.path.exists(FRONTEND_DIR):
    app.mount("/frontend", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
    print("SUCCESS: Frontend mounted at /frontend")
else:
    print("CRITICAL ERROR: Frontend directory NOT found!")

# CORSミドルウェアの設定
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # 開発中は全許可
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# APIルーターの登録
# 各ルーターを動的に読み込み、エラーがあっても全体が停止しないようにする
def include_router_safe(module_path: str, prefix: str, tags: list):
    try:
        # モジュールを動的にインポート
        module = __import__(module_path, fromlist=['router'])
        # routerオブジェクトを取得して登録
        if hasattr(module, 'router'):
            app.include_router(module.router, prefix=prefix, tags=tags)
            print(f"SUCCESS: Loaded API router: {module_path}")
        else:
            print(f"WARNING: No 'router' object found in {module_path}")
    except Exception as e:
        # エラーが発生してもログを出力して続行（アプリケーションをクラッシュさせない）
        print(f"CRITICAL ERROR: Failed to load API router: {module_path}")
        print(f"Reason: {str(e)}")
        # エラーの詳細をトレースバックで表示したい場合は以下を有効化
        # import traceback
        # traceback.print_exc()

# ルーター登録
from src.api import projects, estimations, materials, labors, calculation, pdf_analysis, inventory, formwork, analysis, files, concrete, vectors, calibration, geometric_diff

app.include_router(projects.router, prefix="/api/projects", tags=["Projects"])
app.include_router(estimations.router, prefix="/api", tags=["Estimations"])  # 追加: estimations
app.include_router(materials.router, prefix="/api/materials", tags=["Materials"])
app.include_router(labors.router, prefix="/api/labor-types", tags=["Labor Types"])
app.include_router(calculation.router, prefix="/api/calculation", tags=["Calculation"])
app.include_router(pdf_analysis.router, prefix="/api/pdf-analysis", tags=["PDF Analysis"])
app.include_router(inventory.router, prefix="/api/inventory", tags=["Inventory"])
app.include_router(formwork.router, prefix="/api/formwork", tags=["Formwork"])  # 型枠工事専用API
app.include_router(analysis.router, prefix="/api/analysis", tags=["Analysis"])
app.include_router(files.router, prefix="/api/files", tags=["Files"])
app.include_router(concrete.router, prefix="/api/concrete", tags=["Concrete"])
app.include_router(vectors.router, prefix="/api", tags=["Vectors"])  # ベクター抽出API
app.include_router(calibration.router, prefix="/api", tags=["Calibration"])  # 高度なキャリブレーションAPI
app.include_router(geometric_diff.router, prefix="/api", tags=["Geometric Diff"])  # 幾何学的差分検出API


from fastapi.responses import RedirectResponse

@app.get("/", tags=["Root"])
async def root():
    """
    ルートエンドポイント
    
    フロントエンドアプリケーションへリダイレクト
    """
    return RedirectResponse(url="/frontend/index.html")


@app.get("/health", tags=["Health"])
async def health_check():
    """
    ヘルスチェックエンドポイント
    
    アプリケーションの稼働状態を確認
    """
    return {
        "status": "healthy",
        "app_name": settings.app_name,
        "version": settings.app_version
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "src.main:app",
        host="0.0.0.0",
        port=8000,
        reload=True
    )

