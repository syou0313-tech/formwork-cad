"""
型枠積算APIエンドポイント

DBの空間テーブルから直接データを取得し、
height_mm を使用した正確な型枠面積を計算・返却する
"""

from fastapi import APIRouter, HTTPException
from uuid import UUID

from app.services.formwork_from_db_service import (
    get_formwork_from_db_service,
    FormworkSummary
)

router = APIRouter(prefix="/api/projects", tags=["formwork"])


@router.get("/{project_id}/formwork/calculate", response_model=FormworkSummary)
async def calculate_formwork_from_db(project_id: str):
    """
    プロジェクトの型枠面積をDBから計算
    
    【特徴】
    - DBの height_mm を正確に使用
    - 柱、梁、壁、スラブ、階段の全てを計算
    - 部材ごとの詳細データを返却
    
    Args:
        project_id: プロジェクトUUID
        
    Returns:
        FormworkSummary: 型枠積算結果（集計 + 詳細）
    """
    try:
        service = get_formwork_from_db_service()
        result = service.calculate_project_formwork(project_id)
        return result
    except Exception as e:
        print(f"[ERROR] 型枠計算エラー: {e}")
        raise HTTPException(status_code=500, detail=f"型枠計算に失敗しました: {str(e)}")


@router.get("/{project_id}/formwork/summary")
async def get_formwork_summary(project_id: str):
    """
    プロジェクトの型枠積算サマリーのみを返却（軽量版）
    
    Args:
        project_id: プロジェクトUUID
        
    Returns:
        dict: 集計のみ（詳細なし）
    """
    try:
        service = get_formwork_from_db_service()
        result = service.calculate_project_formwork(project_id)
        
        return {
            "project_id": result.project_id,
            "calculated_at": result.calculated_at,
            "summary": {
                "columns": result.columns,
                "beams": result.beams,
                "walls": result.walls,
                "slabs": result.slabs,
                "stairs": result.stairs,
            },
            "totals": {
                "gross_sqm": result.total_formwork_sqm,
                "deduction_sqm": result.total_deduction_sqm,
                "net_sqm": result.net_formwork_sqm
            }
        }
    except Exception as e:
        print(f"[ERROR] 型枠サマリー取得エラー: {e}")
        raise HTTPException(status_code=500, detail=str(e))
