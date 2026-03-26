"""
検証APIエンドポイント

幾何学的矛盾の検出と自動修正
"""

from fastapi import APIRouter, HTTPException, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.database import get_db
from app.services.geometry_validator import GeometryValidator
from app.schemas.validation_schemas import ValidationResult, Contradiction
from typing import List

router = APIRouter()

@router.post("/validation/check/{project_id}", response_model=ValidationResult)
async def check_validation(
    project_id: str,
    db: AsyncSession = Depends(get_db)
):
    """
    幾何学的検証を実行
    
    Args:
        project_id: プロジェクトID
        
    Returns:
        検証結果
    """
    try:
        validator = GeometryValidator(db)
        contradictions = await validator.detect_contradictions(project_id)
        
        # 部材総数を取得
        from sqlalchemy import text
        count_query = text("""
            SELECT 
                (SELECT COUNT(*) FROM project_walls WHERE project_id = :project_id) +
                (SELECT COUNT(*) FROM project_columns WHERE project_id = :project_id) +
                (SELECT COUNT(*) FROM project_beams WHERE project_id = :project_id) +
                (SELECT COUNT(*) FROM project_slabs WHERE project_id = :project_id) AS total
        """)
        
        result = await db.execute(count_query, {"project_id": project_id})
        total_members = result.scalar() or 0
        
        return ValidationResult(
            project_id=project_id,
            contradictions=contradictions,
            is_valid=len(contradictions) == 0,
            total_members=total_members
        )
        
    except Exception as e:
        print(f"❌ Error in validation: {e}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/validation/contradictions/{project_id}", response_model=List[Contradiction])
async def get_contradictions(
    project_id: str,
    db: AsyncSession = Depends(get_db)
):
    """
    矛盾のリストを取得
    
    Args:
        project_id: プロジェクトID
        
    Returns:
        矛盾のリスト
    """
    try:
        validator = GeometryValidator(db)
        contradictions = await validator.detect_contradictions(project_id)
        
        return contradictions
        
    except Exception as e:
        print(f"❌ Error fetching contradictions: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/validation/summary/{project_id}")
async def get_validation_summary(
    project_id: str,
    db: AsyncSession = Depends(get_db)
):
    """
    検証サマリーを取得
    
    Args:
        project_id: プロジェクトID
        
    Returns:
        検証サマリー
    """
    try:
        validator = GeometryValidator(db)
        contradictions = await validator.detect_contradictions(project_id)
        
        # タイプ別に集計
        summary = {}
        for c in contradictions:
            if c.type not in summary:
                summary[c.type] = 0
            summary[c.type] += 1
        
        return {
            "project_id": project_id,
            "total_contradictions": len(contradictions),
            "is_valid": len(contradictions) == 0,
            "by_type": summary,
            "severity_breakdown": {
                "high": len([c for c in contradictions if c.severity == "high"]),
                "medium": len([c for c in contradictions if c.severity == "medium"]),
                "low": len([c for c in contradictions if c.severity == "low"])
            }
        }
        
    except Exception as e:
        print(f"❌ Error in validation summary: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/validation/auto-fix/{project_id}")
async def auto_fix_contradictions(
    project_id: str,
    db: AsyncSession = Depends(get_db)
):
    """
    AI再考で自動修正
    
    幾何学的矛盾を検出し、AIに再分析させて自動修正する。
    
    Args:
        project_id: プロジェクトID
        
    Returns:
        修正結果
    """
    try:
        from app.services.llm_engine import analyze_with_feedback_loop
        
        # TODO: プロジェクトの図面パスを取得
        # drawing = await get_project_drawing(project_id, db)
        # image_path = drawing.image_path
        
        # 仮の実装: フィードバックループを実行
        print(f"🔧 [AUTO-FIX] プロジェクト {project_id} の自動修正を開始")
        
        # 現在の矛盾を取得
        validator = GeometryValidator(db)
        contradictions = await validator.detect_contradictions(project_id)
        
        if not contradictions:
            return {
                "message": "矛盾は検出されませんでした。修正の必要はありません。",
                "contradictions": [],
                "fixed": False
            }
        
        # TODO: フィードバックループで再分析
        # result = await analyze_with_feedback_loop(
        #     image_path,
        #     project_id,
        #     db
        # )
        
        return {
            "message": f"{len(contradictions)}件の矛盾を検出しました。AI再分析機能は開発中です。",
            "contradictions": [c.dict() for c in contradictions],
            "fixed": False,
            "note": "フィードバックループ機能は実装済みですが、図面パス取得機能が未実装です。"
        }
        
    except Exception as e:
        print(f"❌ Error in auto-fix: {e}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/validation/compare-calculations/{project_id}")
async def compare_calculations(
    project_id: str,
    calculation_data: dict,
    tolerance_percent: float = 1.0,
    db: AsyncSession = Depends(get_db)
):
    """2種類の計算方法で型枠数量を比較
    
    Args:
        project_id: プロジェクトID
        calculation_data: フロントエンドから送信された計算結果
            - postgis_result: PostGIS計算結果
            - manifold_result: Manifold-3d計算結果
        tolerance_percent: 許容誤差（パーセント）
        
    Returns:
        比較結果
    \"""
    from app.services.calculation_comparator import (
        CalculationComparator,
        CalculationResult
    )
    
    try:
        # フロントエンドから送信された結果を取得
        postgis_data = calculation_data.get('postgis_result', {})
        manifold_data = calculation_data.get('manifold_result', {})
        
        # CalculationResultオブジェクトに変換
        result_postgis = CalculationResult(
            method=postgis_data.get('method', 'postgis'),
            total_formwork_sqm=postgis_data.get('total_formwork_sqm', 0.0),
            columns_sqm=postgis_data.get('columns_sqm', 0.0),
            beams_sqm=postgis_data.get('beams_sqm', 0.0),
            walls_sqm=postgis_data.get('walls_sqm', 0.0),
            slabs_sqm=postgis_data.get('slabs_sqm', 0.0),
            execution_time_ms=postgis_data.get('execution_time_ms', 0.0)
        )
        
        result_manifold = CalculationResult(
            method=manifold_data.get('method', 'manifold-3d'),
            total_formwork_sqm=manifold_data.get('total_formwork_sqm', 0.0),
            columns_sqm=manifold_data.get('columns_sqm', 0.0),
            beams_sqm=manifold_data.get('beams_sqm', 0.0),
            walls_sqm=manifold_data.get('walls_sqm', 0.0),
            slabs_sqm=manifold_data.get('slabs_sqm', 0.0),
            execution_time_ms=manifold_data.get('execution_time_ms', 0.0)
        )
        
        # 比較
        comparator = CalculationComparator(tolerance_percent=tolerance_percent)
        comparison = comparator.compare(result_postgis, result_manifold)
        
        return {
            "project_id": project_id,
            "comparison": comparison,
            "note": "PostGIS（サーバー）とManifold-3d（ブラウザ）の計算結果を比較しました。"
        }
        
    except Exception as e:
        print(f"❌ Error in compare_calculations: {e}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"計算比較に失敗しました: {str(e)}")

