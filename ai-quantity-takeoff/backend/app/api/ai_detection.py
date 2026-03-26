"""
AI検出API

部材検出のRESTエンドポイント
"""

from fastapi import APIRouter, HTTPException, UploadFile, File, Form
from typing import Optional, List
import tempfile
import os

from app.services.ai_detection_service import get_ai_detection_service, DetectionResult

router = APIRouter(prefix="/api/ai-detection", tags=["AI Detection"])


@router.get("/status")
async def get_status():
    """AI検出サービスの状態を取得"""
    service = get_ai_detection_service()
    return {
        "status": "active",
        "provider": service.provider_name,
        "message": "AI Detection Service is ready"
    }


@router.post("/detect/pdf", response_model=None)
async def detect_from_pdf(
    file: UploadFile = File(...),
    pages: Optional[str] = Form(None)
):
    """
    PDFファイルから部材を検出
    
    Args:
        file: PDFファイル
        pages: 解析するページ番号（カンマ区切り、例: "1,2,3"）
    
    Returns:
        検出結果
    """
    # ファイルを一時保存
    suffix = os.path.splitext(file.filename)[1] if file.filename else ".pdf"
    
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        content = await file.read()
        tmp.write(content)
        tmp_path = tmp.name
    
    try:
        # ページ番号をパース
        page_nums = None
        if pages:
            page_nums = [int(p.strip()) for p in pages.split(",") if p.strip()]
        
        # 検出実行
        service = get_ai_detection_service()
        result = await service.detect_elements(pdf_path=tmp_path, page_nums=page_nums)
        
        return result.model_dump()
    
    finally:
        # 一時ファイルを削除
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)


@router.post("/detect/vectors")
async def detect_from_vectors(
    vectors: List[dict]
):
    """
    ベクターデータから部材を検出
    
    Args:
        vectors: ベクターデータのリスト
    
    Returns:
        検出結果
    """
    if not vectors:
        raise HTTPException(status_code=400, detail="Vectors list is empty")
    
    service = get_ai_detection_service()
    result = await service.detect_elements(vectors=vectors)
    
    return result.model_dump()


@router.get("/mock/{drawing_type}")
async def get_mock_detection(
    drawing_type: str = "structure"
):
    """
    モックデータを直接取得（開発用）
    
    Args:
        drawing_type: "structure" または "design"
    
    Returns:
        モック検出結果
    """
    # モックPDFパスを生成（実際のファイルは不要）
    mock_pdf = f"/tmp/mock_{drawing_type}.pdf"
    
    service = get_ai_detection_service()
    result = await service.detect_elements(pdf_path=mock_pdf)
    
    return result.model_dump()


@router.post("/pipeline/{project_id}")
async def run_detection_pipeline(
    project_id: str,
    drawing_id: Optional[str] = None,
    use_ai: bool = True
):
    """
    AI検出パイプラインを実行
    
    プロジェクトの図面画像から自動的に部材を検出し、DBに登録する
    
    Phase 1: ページ分類（伏図/リスト/断面図等）
    Phase 2: 部材検出・カウント
    Phase 3: 寸法抽出
    Phase 4: DB登録
    
    Args:
        project_id: プロジェクトID
        drawing_id: 図面ID（省略時は全図面）
        use_ai: Vertex AI Gemini を使用するか（デフォルトTrue）
    
    Returns:
        パイプライン実行結果
    """
    from app.services.ai_detection_pipeline import get_ai_detection_pipeline
    
    # 画像ディレクトリを特定
    # TODO: DBから図面情報を取得して適切なディレクトリを決定
    image_dir = "/app/uploads"
    
    # パイプライン実行
    pipeline = get_ai_detection_pipeline(use_ai=use_ai)
    result = await pipeline.run_pipeline(
        project_id=project_id,
        drawing_id=drawing_id or "default",
        image_dir=image_dir
    )
    
    return result.model_dump()


@router.get("/pipeline/{project_id}/status")
async def get_pipeline_status(project_id: str):
    """
    パイプライン実行状況を取得
    
    Args:
        project_id: プロジェクトID
    
    Returns:
        パイプライン状況
    """
    # TODO: 実際のステータス管理を実装
    return {
        "project_id": project_id,
        "status": "ready",
        "last_run": None,
        "members_registered": {
            "columns": 18,
            "girders": 18,
            "walls": 0,
            "slabs": 0
        }
    }
