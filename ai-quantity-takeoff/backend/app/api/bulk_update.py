"""
一括更新API
複数の部材に対して一括で操作を行うエンドポイント
"""

from typing import Dict, Any, List, Literal
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel, Field

from app.db.database import get_db
from app.services.layer_manager import LayerManager


router = APIRouter()


# --- リクエストスキーマ ---

class BulkPromoteRequest(BaseModel):
    """一括昇格リクエスト"""
    element_ids: List[int] = Field(..., description="昇格させる部材IDのリスト")
    element_type: Literal["column", "beam", "wall", "slab"] = Field(..., description="部材タイプ")


class BulkUpdateAttributesRequest(BaseModel):
    """一括属性更新リクエスト"""
    element_ids: List[int] = Field(..., description="更新する部材IDのリスト")
    element_type: Literal["column", "beam", "wall", "slab"] = Field(..., description="部材タイプ")
    updates: Dict[str, Any] = Field(..., description="更新する属性の辞書")


class FilterRequest(BaseModel):
    """フィルタリングリクエスト"""
    element_type: Literal["column", "beam", "wall", "slab"] | None = Field(None, description="部材タイプ")
    layer: Literal["L1_AI", "L2_CONFIRMED"] | None = Field(None, description="レイヤー")
    status: Literal["ai_suggestion", "confirmed", "manual"] | None = Field(None, description="ステータス")
    min_confidence: float | None = Field(None, ge=0.0, le=1.0, description="最小信頼度")


# --- エンドポイント ---

@router.post("/projects/{project_id}/bulk/promote")
async def bulk_promote(
    project_id: UUID,
    data: BulkPromoteRequest,
    db: AsyncSession = Depends(get_db)
) -> Dict[str, Any]:
    """
    複数の部材を L1_AI → L2_CONFIRMED へ一括昇格
    
    Args:
        project_id: プロジェクトID
        data: 昇格リクエスト
    
    Returns:
        更新件数と結果
    """
    layer_manager = LayerManager(db)
    
    try:
        result = await layer_manager.bulk_promote(
            element_ids=data.element_ids,
            element_type=data.element_type
        )
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.put("/projects/{project_id}/bulk/update-attributes")
async def bulk_update_attributes(
    project_id: UUID,
    data: BulkUpdateAttributesRequest,
    db: AsyncSession = Depends(get_db)
) -> Dict[str, Any]:
    """
    複数の部材の属性を一括更新
    
    Args:
        project_id: プロジェクトID
        data: 更新リクエスト
    
    Returns:
        更新結果
    """
    layer_manager = LayerManager(db)
    
    updated_elements = []
    errors = []
    
    for element_id in data.element_ids:
        try:
            result = await layer_manager.update_element_attributes(
                element_id=element_id,
                element_type=data.element_type,
                updates=data.updates
            )
            updated_elements.append(result)
        except ValueError as e:
            errors.append({"element_id": element_id, "error": str(e)})
    
    return {
        "updated_count": len(updated_elements),
        "error_count": len(errors),
        "updated_elements": updated_elements,
        "errors": errors
    }


@router.post("/projects/{project_id}/bulk/filter")
async def filter_elements(
    project_id: UUID,
    filters: FilterRequest,
    db: AsyncSession = Depends(get_db)
) -> Dict[str, List[Dict]]:
    """
    フィルタ条件に基づいて部材を検索
    
    Args:
        project_id: プロジェクトID
        filters: フィルタ条件
    
    Returns:
        フィルタされた部材データ
    """
    layer_manager = LayerManager(db)
    
    try:
        result = await layer_manager.filter_elements(
            project_id=project_id,
            filters=filters.model_dump(exclude_unset=True)
        )
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/projects/{project_id}/layers/{layer}")
async def get_elements_by_layer(
    project_id: UUID,
    layer: Literal["L1_AI", "L2_CONFIRMED"],
    element_type: Literal["column", "beam", "wall", "slab"] | None = None,
    db: AsyncSession = Depends(get_db)
) -> Dict[str, List[Dict]]:
    """
    指定レイヤーの部材を取得
    
    Args:
        project_id: プロジェクトID
        layer: レイヤー (L1_AI or L2_CONFIRMED)
        element_type: 部材タイプ (オプション)
    
    Returns:
        部材データの辞書
    """
    layer_manager = LayerManager(db)
    
    try:
        result = await layer_manager.get_elements_by_layer(
            project_id=project_id,
            layer=layer,
            element_type=element_type
        )
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/projects/{project_id}/elements/{element_type}/{element_id}/promote")
async def promote_single_element(
    project_id: UUID,
    element_type: Literal["column", "beam", "wall", "slab"],
    element_id: int,
    db: AsyncSession = Depends(get_db)
) -> Dict[str, Any]:
    """
    単一の部材を L1_AI → L2_CONFIRMED へ昇格
    
    Args:
        project_id: プロジェクトID
        element_type: 部材タイプ
        element_id: 部材ID
    
    Returns:
        更新後の部材データ
    """
    layer_manager = LayerManager(db)
    
    try:
        result = await layer_manager.promote_to_confirmed(
            element_id=element_id,
            element_type=element_type
        )
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
