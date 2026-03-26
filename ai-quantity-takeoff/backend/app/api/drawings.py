"""
図面管理API
プロジェクトの図面データを取得・管理
"""

from fastapi import APIRouter, HTTPException, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, text
from app.db.database import get_db
import os

router = APIRouter()

@router.get("/projects/{project_id}/drawing")
async def get_project_drawing(
    project_id: str,
    db: AsyncSession = Depends(get_db)
):
    """
    プロジェクトの図面データを取得
    """
    try:
        # drawingsテーブルから図面情報を取得
        query = text("""
            SELECT id, filename, storage_path, scale, created_at
            FROM drawings
            WHERE project_id = :project_id
            ORDER BY created_at DESC
            LIMIT 1
        """)
        
        result = await db.execute(query, {"project_id": project_id})
        drawing = result.fetchone()
        
        if not drawing:
            raise HTTPException(status_code=404, detail="図面が見つかりません")
        
        return {
            "id": drawing.id,
            "filename": drawing.filename,
            "storage_path": drawing.storage_path,
            "image_url": drawing.storage_path,  # 相対パスを返す（プロキシ経由でアクセス）
            "scale": drawing.scale,
            "created_at": drawing.created_at.isoformat() if drawing.created_at else None
        }
        
    except HTTPException:
        raise
    except Exception as e:
        print(f"❌ Error fetching drawing: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/projects/{project_id}/drawings")
async def get_project_drawings(
    project_id: str,
    db: AsyncSession = Depends(get_db)
):
    """
    プロジェクトの全図面を取得
    """
    try:
        query = text("""
            SELECT id, filename, storage_path, scale, created_at
            FROM drawings
            WHERE project_id = :project_id
            ORDER BY created_at DESC
        """)
        
        result = await db.execute(query, {"project_id": project_id})
        drawings = result.fetchall()
        
        return {
            "drawings": [
                {
                    "id": d.id,
                    "filename": d.filename,
                    "storage_path": d.storage_path,
                    "image_url": d.storage_path,  # 相対パスを返す（プロキシ経由でアクセス）
                    "scale": d.scale,
                    "created_at": d.created_at.isoformat() if d.created_at else None
                }
                for d in drawings
            ]
        }
        
    except Exception as e:
        print(f"❌ Error fetching drawings: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/drawings/{drawing_id}/classify")
async def classify_drawing_pages(
    drawing_id: str,
    use_ai: bool = True,
    db: AsyncSession = Depends(get_db)
):
    """
    図面の全ページを積算士ドメインで分類
    
    - plan_floor: 伏図（柱・梁の配置を拾う）
    - section: 断面図（階高を拾う）
    - member_list: 部材リスト（寸法を拾う）
    - foundation: 基礎伏図
    - その他: 積算対象外
    
    Args:
        drawing_id: 図面ID
        use_ai: Vertex AI Geminiを使用するか（デフォルトTrue）
    """
    try:
        # 図面情報を取得
        query = text("""
            SELECT id, storage_path, filename
            FROM drawings
            WHERE id = :drawing_id
        """)
        
        result = await db.execute(query, {"drawing_id": drawing_id})
        drawing = result.fetchone()
        
        if not drawing:
            raise HTTPException(status_code=404, detail="図面が見つかりません")
        
        # PDFファイルパスを構築
        pdf_path = drawing.storage_path
        if not pdf_path.startswith("/"):
            pdf_path = os.path.join("/app/uploads", pdf_path)
        
        if not os.path.exists(pdf_path):
            raise HTTPException(status_code=404, detail=f"PDFファイルが見つかりません: {pdf_path}")
        
        # ページ分類実行
        from app.services.semantic_structure_classifier import get_semantic_page_classifier
        
        classifier = get_semantic_page_classifier(use_ai=use_ai)
        classification_results = await classifier.classify_all_pages(pdf_path)
        
        # 積算対象ページを抽出
        estimation_pages = classifier.get_estimation_pages(classification_results)
        
        return {
            "drawing_id": drawing_id,
            "filename": drawing.filename,
            "total_pages": len(classification_results),
            "pages": classification_results,
            "estimation_pages": estimation_pages,
            "summary": {
                "plan_floor_count": len(estimation_pages["plan_floor"]),
                "member_list_count": len(estimation_pages["member_list"]),
                "section_count": len(estimation_pages["section"]),
                "foundation_count": len(estimation_pages["foundation"])
            }
        }
        
    except HTTPException:
        raise
    except Exception as e:
        print(f"❌ Error classifying drawing: {e}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))
