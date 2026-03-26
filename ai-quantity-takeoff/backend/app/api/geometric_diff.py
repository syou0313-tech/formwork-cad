"""
幾何学的差分検出API
設計ベクターとAI推論結果の差分を検出するエンドポイント
"""

from fastapi import APIRouter, HTTPException, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel
from typing import Dict, List, Optional

from app.db.database import get_db
from app.services.geometric_diff_detector import GeometricDiffDetector

router = APIRouter()


class DifferenceStatistics(BaseModel):
    """差分統計情報"""
    total_design_vectors: int
    total_ai_predictions: int
    missing_count: int
    extra_count: int
    misaligned_count: int
    matched_count: int
    accuracy_rate: float


class GeometricDifferenceResponse(BaseModel):
    """幾何学的差分レスポンス"""
    drawing_id: str
    tolerance_mm: float
    missing: List[Dict]
    extra: List[Dict]
    misaligned: List[Dict]
    matched: List[Dict]
    statistics: DifferenceStatistics


@router.get("/drawings/{drawing_id}/diff")
async def get_geometric_diff(
    drawing_id: str,
    tolerance_mm: float = Query(default=10.0, ge=0.1, le=100.0, description="許容誤差（mm単位）"),
    db: AsyncSession = Depends(get_db)
):
    """
    幾何学的差分を取得
    
    Args:
        drawing_id: 図面ID
        tolerance_mm: 許容誤差（デフォルト10mm、範囲: 0.1-100mm）
        db: データベースセッション
    
    Returns:
        差分検出結果
    """
    try:
        detector = GeometricDiffDetector(db)
        diff_result = await detector.detect_differences(drawing_id, tolerance_mm)
        
        return {
            "drawing_id": drawing_id,
            "tolerance_mm": tolerance_mm,
            "missing": diff_result["missing"],
            "extra": diff_result["extra"],
            "misaligned": diff_result["misaligned"],
            "matched": diff_result["matched"],
            "statistics": diff_result["statistics"]
        }
    
    except Exception as e:
        print(f"❌ Error getting geometric diff: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/drawings/{drawing_id}/statistics")
async def get_drawing_statistics(
    drawing_id: str,
    db: AsyncSession = Depends(get_db)
):
    """
    図面の統計情報を取得
    
    Args:
        drawing_id: 図面ID
        db: データベースセッション
    
    Returns:
        統計情報
    """
    try:
        detector = GeometricDiffDetector(db)
        statistics = await detector.get_statistics(drawing_id)
        
        return {
            "drawing_id": drawing_id,
            "statistics": statistics
        }
    
    except Exception as e:
        print(f"❌ Error getting drawing statistics: {e}")
        raise HTTPException(status_code=500, detail=str(e))
