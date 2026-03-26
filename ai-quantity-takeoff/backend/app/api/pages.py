"""
ページ選択API

PDFから積算対象ページを抽出するAPIエンドポイント
"""

from fastapi import APIRouter, HTTPException, UploadFile, File
from typing import List, Optional
from pydantic import BaseModel
import os
import tempfile
import shutil

from app.services.page_selector import get_page_selector


router = APIRouter(prefix="/api/pages", tags=["pages"])


class PageInfo(BaseModel):
    page_num: int
    page_type: str
    floor: Optional[str] = None
    estimation_value: Optional[str] = None
    priority: int
    priority_name: str
    is_estimation_target: bool


class PageAnalysisResponse(BaseModel):
    total_pages: int
    scanned_pages: int
    estimation_pages: List[PageInfo]
    summary: dict


class PageSelectionRequest(BaseModel):
    pdf_path: str
    include_types: Optional[List[str]] = None
    exclude_pages: Optional[List[int]] = None
    max_pages: Optional[int] = None


@router.post("/analyze", response_model=PageAnalysisResponse)
async def analyze_pdf_pages(file: UploadFile = File(...)):
    """
    PDFをアップロードしてページ構成を分析
    
    Returns:
        - total_pages: 総ページ数
        - estimation_pages: 積算対象ページ一覧
        - summary: ページタイプ別の集計
    """
    if not file.filename.lower().endswith('.pdf'):
        raise HTTPException(status_code=400, detail="PDFファイルのみ対応しています")
    
    # 一時ファイルとして保存
    with tempfile.NamedTemporaryFile(delete=False, suffix='.pdf') as tmp:
        shutil.copyfileobj(file.file, tmp)
        tmp_path = tmp.name
    
    try:
        selector = get_page_selector(use_ai=False)  # 高速モード
        result = selector.analyze_pdf(tmp_path, quick_scan=True)
        
        return PageAnalysisResponse(
            total_pages=result["total_pages"],
            scanned_pages=result["scanned_pages"],
            estimation_pages=[PageInfo(**p) for p in result["estimation_pages"]],
            summary=result["summary"]
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"PDF分析エラー: {str(e)}")
    finally:
        # 一時ファイル削除
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


@router.post("/analyze-path")
async def analyze_pdf_by_path(pdf_path: str, quick_scan: bool = True):
    """
    既存のPDFファイルパスを指定してページ構成を分析
    
    Args:
        pdf_path: サーバー上のPDFファイルパス
        quick_scan: Trueなら高速スキャンモード
    """
    if not os.path.exists(pdf_path):
        raise HTTPException(status_code=404, detail=f"ファイルが見つかりません: {pdf_path}")
    
    try:
        selector = get_page_selector(use_ai=False)
        result = selector.analyze_pdf(pdf_path, quick_scan=quick_scan)
        
        return {
            "total_pages": result["total_pages"],
            "scanned_pages": result["scanned_pages"],
            "estimation_pages": result["estimation_pages"],
            "all_pages": result["all_pages"],
            "summary": result["summary"]
        }
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"PDF分析エラー: {str(e)}")


@router.post("/select")
async def select_estimation_pages(request: PageSelectionRequest):
    """
    積算に必要なページを選択
    
    フィルタリングオプション:
    - include_types: 含めるページタイプ（plan_floor, section 等）
    - exclude_pages: 除外するページ番号
    - max_pages: 最大ページ数
    """
    if not os.path.exists(request.pdf_path):
        raise HTTPException(status_code=404, detail=f"ファイルが見つかりません: {request.pdf_path}")
    
    try:
        selector = get_page_selector(use_ai=False)
        selected = selector.select_pages_for_estimation(
            pdf_path=request.pdf_path,
            include_types=request.include_types,
            exclude_pages=request.exclude_pages,
            max_pages=request.max_pages
        )
        
        return {
            "selected_count": len(selected),
            "pages": selected
        }
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"ページ選択エラー: {str(e)}")


@router.get("/types")
async def get_page_types():
    """
    利用可能なページタイプ一覧を取得
    """
    from app.services.semantic_structure_classifier import StructurePageType
    from app.services.page_selector import PAGE_TYPE_PRIORITY, PagePriority
    
    types = []
    for page_type in StructurePageType:
        priority = PAGE_TYPE_PRIORITY.get(page_type, PagePriority.SKIP)
        types.append({
            "type": page_type.value,
            "priority": priority.value,
            "priority_name": priority.name,
            "is_estimation_target": priority != PagePriority.SKIP,
            "description": _get_type_description(page_type)
        })
    
    return {"types": types}


def _get_type_description(page_type) -> str:
    """ページタイプの説明を取得"""
    from app.services.semantic_structure_classifier import StructurePageType
    
    descriptions = {
        StructurePageType.PLAN_FLOOR: "伏図（柱・梁の配置位置）",
        StructurePageType.FOUNDATION: "基礎伏図",
        StructurePageType.SECTION: "断面図（階高・開口寸法）",
        StructurePageType.MEMBER_LIST: "部材リスト（サイズ確認用）",
        StructurePageType.DETAIL: "詳細図",
        StructurePageType.ELEVATION: "立面図",
        StructurePageType.COVER: "表紙",
        StructurePageType.OTHER: "その他",
    }
    return descriptions.get(page_type, "不明")
