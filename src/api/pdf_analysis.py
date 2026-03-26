"""
PDF解析API

PDFファイルからプロジェクト情報を抽出するエンドポイント
"""
from fastapi import APIRouter, UploadFile, File, HTTPException
import tempfile
import os

from src.services.ai_service import ai_service
from src.services.hybrid_analysis_service import hybrid_analysis_service
from fastapi import Form

router = APIRouter()

@router.post("/analyze-pdf")
async def analyze_pdf(files: list[UploadFile] = File(...)):
    """
    PDFファイルからプロジェクト情報を抽出 (AI解析)
    複数ファイル対応 (構造図・意匠図など)
    
    Args:
        files: アップロードされたPDFファイルのリスト
        
    Returns:
        抽出されたプロジェクト情報と積算明細
    """
    # PDFファイルのみ許可 & 一時ファイル保存
    tmp_paths = []
    try:
        for file in files:
            if not file.filename.endswith('.pdf'):
                raise HTTPException(status_code=400, detail=f"PDFファイルのみアップロード可能です: {file.filename}")
            
            with tempfile.NamedTemporaryFile(delete=False, suffix='.pdf') as tmp_file:
                content = await file.read()
                tmp_file.write(content)
                tmp_paths.append(tmp_file.name)
        
        # AIサービスを使用して一括解析
        try:
            result = await ai_service.analyze_pdf_multi(tmp_paths)
        finally:
            # 解析完了後に一時ファイルを削除
            for path in tmp_paths:
                if os.path.exists(path):
                    os.unlink(path)
        
        return result
        
    except Exception as e:
        # エラー時も一時ファイルを削除
        for path in tmp_paths:
            if os.path.exists(path):
                os.unlink(path)
        raise HTTPException(status_code=500, detail=f"PDF解析エラー: {str(e)}")



import json

@router.post("/analyze-hybrid")
async def analyze_hybrid(
    file: UploadFile = File(...), 
    instruction: str = Form("Analyze everything"),
    page_number: int = Form(1),
    project_knowledge: str = Form("{}")
):
    """
    ハイブリッド解析 (Semantic + Deterministic + Context-Aware)
    PDFまたはDXFをアップロードし、Gemini VisionとDeterministic Toolを用いて高精度な解析を行います。
    project_knowledge: JSON string containing 'concrete_strength', 'finishes', etc.
    """
    import time
    start_time = time.time()
    
    print("=" * 80)
    print(f"[API] /analyze-hybrid CALLED at {time.strftime('%H:%M:%S')}")
    print(f"[API] File: {file.filename}, Page: {page_number}, Instruction: {instruction}")
    print("=" * 80)
    
    tmp_path = None
    try:
        suffix = os.path.splitext(file.filename)[1].lower()
        if suffix not in ['.pdf', '.dxf']:
            raise HTTPException(status_code=400, detail=f"対応フォーマット: .pdf, .dxf (受信: {suffix})")

        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp_file:
            content = await file.read()
            tmp_file.write(content)
            tmp_path = tmp_file.name
        
        print(f"[API] Temporary file created: {tmp_path}")
        
        # Parse Knowledge
        knowledge_dict = {}
        try:
            knowledge_dict = json.loads(project_knowledge)
            print(f"[API] Project Knowledge: {knowledge_dict}")
        except:
            print("[API] No valid project knowledge provided")
            pass # Ignore invalid JSON
        
        # Hybrid Analysis Execution
        print(f"[API] Starting Hybrid Analysis...")
        result = hybrid_analysis_service.process_request(tmp_path, instruction, page_number, knowledge_dict)
        
        elapsed = time.time() - start_time
        print(f"[API] Analysis completed in {elapsed:.2f} seconds")
        print(f"[API] Result status: {result.get('status')}")
        print(f"[API] Semantic info: {result.get('semantic_info')}")
        print(f"[API] Vector count: {len(result.get('calculation', {}).get('vectors', []))}")
        print("=" * 80)
        
        return result
        
    except Exception as e:
        elapsed = time.time() - start_time
        print(f"[API] ERROR after {elapsed:.2f} seconds: {str(e)}")
        print("=" * 80)
        raise HTTPException(status_code=500, detail=f"解析エラー: {str(e)}")
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.unlink(tmp_path)
            print(f"[API] Temporary file deleted: {tmp_path}")


@router.post("/scan-project/{project_id}")
async def scan_project_endpoint(project_id: str):
    """
    [Phase 12] Bulk Project Scan
    Scans all PDFs in the project folder and classifies them (Floor Plan vs Specification).
    """
    try:
        # Construct path: uploads/projects/{project_id}
        base_dir = os.path.join(os.getcwd(), 'uploads', 'projects', str(project_id))
        
        if not os.path.exists(base_dir):
            return {
                "status": "success",
                "project_id": project_id,
                "total_files": 0,
                "assets": [],
                "project_knowledge": {},
                "message": "Project directory empty or not created yet."
            }
            
        # Execute Bulk Scan
        scan_results = hybrid_analysis_service.scan_entire_project(base_dir)

        # [Phase 12] Knowledge Extraction
        knowledge = hybrid_analysis_service.extract_project_knowledge(base_dir, scan_results)
        
        return {
            "status": "success",
            "project_id": project_id,
            "total_files": len(scan_results),
            "assets": scan_results,
            "project_knowledge": knowledge
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
