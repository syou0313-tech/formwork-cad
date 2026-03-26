"""
手動入力API
積算士が手動で部材を追加・編集・削除するためのエンドポイント
"""

from typing import Dict, Any, Literal
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from shapely.geometry import box
from geoalchemy2.shape import from_shape

from app.db.database import get_db
from app.models.spatial import SpatialColumn, SpatialBeam, SpatialWall, SpatialSlab
from app.schemas.spatial_schemas import (
    SpatialColumnCreate,
    SpatialColumnResponse,
    SpatialBeamCreate,
    SpatialBeamResponse,
    SpatialWallCreate,
    SpatialWallResponse,
    SpatialSlabCreate,
    SpatialSlabResponse,
)
from pydantic import BaseModel, Field


router = APIRouter()


# --- リクエストスキーマ ---

class ManualColumnCreate(BaseModel):
    """柱の手動作成リクエスト"""
    width_mm: float = Field(..., gt=0, description="幅（mm）")
    depth_mm: float = Field(..., gt=0, description="奥行き（mm）")
    height_mm: float = Field(..., gt=0, description="高さ（mm）")
    position_x: float = Field(..., description="X座標（m）")
    position_y: float = Field(..., description="Y座標（m）")
    column_type_name: str | None = Field(None, description="柱タイプ名")


class ManualBeamCreate(BaseModel):
    """梁の手動作成リクエスト"""
    width_mm: float = Field(..., gt=0, description="幅（mm）")
    height_mm: float = Field(..., gt=0, description="高さ（mm）")
    length_mm: float = Field(..., gt=0, description="長さ（mm）")
    start_x: float = Field(..., description="始点X座標（m）")
    start_y: float = Field(..., description="始点Y座標（m）")
    end_x: float = Field(..., description="終点X座標（m）")
    end_y: float = Field(..., description="終点Y座標（m）")
    beam_type_name: str | None = Field(None, description="梁タイプ名")


class ManualWallCreate(BaseModel):
    """壁の手動作成リクエスト"""
    thickness_mm: float = Field(..., gt=0, description="厚さ（mm）")
    height_mm: float = Field(..., gt=0, description="高さ（mm）")
    start_x: float = Field(..., description="始点X座標（m）")
    start_y: float = Field(..., description="始点Y座標（m）")
    end_x: float = Field(..., description="終点X座標（m）")
    end_y: float = Field(..., description="終点Y座標（m）")
    wall_type_name: str | None = Field(None, description="壁タイプ名")


class ManualSlabCreate(BaseModel):
    """スラブの手動作成リクエスト"""
    thickness_mm: float = Field(..., gt=0, description="厚さ（mm）")
    min_x: float = Field(..., description="最小X座標（m）")
    min_y: float = Field(..., description="最小Y座標（m）")
    max_x: float = Field(..., description="最大X座標（m）")
    max_y: float = Field(..., description="最大Y座標（m）")
    slab_type_name: str | None = Field(None, description="スラブタイプ名")


class ElementUpdateRequest(BaseModel):
    """部材更新リクエスト"""
    width_mm: float | None = None
    depth_mm: float | None = None
    height_mm: float | None = None
    length_mm: float | None = None
    thickness_mm: float | None = None
    type_name: str | None = None


# --- エンドポイント ---

@router.post("/projects/{project_id}/manual/column", response_model=SpatialColumnResponse)
async def create_manual_column(
    project_id: UUID,
    data: ManualColumnCreate,
    db: AsyncSession = Depends(get_db)
) -> SpatialColumnResponse:
    """
    柱を手動で追加
    """
    # ジオメトリ作成 (矩形ポリゴン)
    width_m = data.width_mm / 1000
    depth_m = data.depth_mm / 1000
    
    polygon = box(
        data.position_x - width_m / 2,
        data.position_y - depth_m / 2,
        data.position_x + width_m / 2,
        data.position_y + depth_m / 2
    )
    
    # DBモデル作成
    column = SpatialColumn(
        project_id=project_id,
        geometry=from_shape(polygon, srid=4326),
        width_mm=data.width_mm,
        depth_mm=data.depth_mm,
        height_mm=data.height_mm,
        column_type_name=data.column_type_name,
        layer="L2_CONFIRMED",
        status="manual",
        edited_by_user=True,
    )
    
    db.add(column)
    await db.commit()
    await db.refresh(column)
    
    return column


@router.post("/projects/{project_id}/manual/beam", response_model=SpatialBeamResponse)
async def create_manual_beam(
    project_id: UUID,
    data: ManualBeamCreate,
    db: AsyncSession = Depends(get_db)
) -> SpatialBeamResponse:
    """
    梁を手動で追加
    """
    # ジオメトリ作成 (線形を矩形に拡張)
    width_m = data.width_mm / 1000
    
    # 簡易的な矩形作成 (実際は線形に垂直な矩形を作成すべき)
    polygon = box(
        min(data.start_x, data.end_x) - width_m / 2,
        min(data.start_y, data.end_y) - width_m / 2,
        max(data.start_x, data.end_x) + width_m / 2,
        max(data.start_y, data.end_y) + width_m / 2
    )
    
    beam = SpatialBeam(
        project_id=project_id,
        geometry=from_shape(polygon, srid=4326),
        width_mm=data.width_mm,
        height_mm=data.height_mm,
        length_mm=data.length_mm,
        beam_type_name=data.beam_type_name,
        layer="L2_CONFIRMED",
        status="manual",
        edited_by_user=True,
    )
    
    db.add(beam)
    await db.commit()
    await db.refresh(beam)
    
    return beam


@router.post("/projects/{project_id}/manual/wall", response_model=SpatialWallResponse)
async def create_manual_wall(
    project_id: UUID,
    data: ManualWallCreate,
    db: AsyncSession = Depends(get_db)
) -> SpatialWallResponse:
    """
    壁を手動で追加
    """
    thickness_m = data.thickness_mm / 1000
    
    # 簡易的な矩形作成
    polygon = box(
        min(data.start_x, data.end_x) - thickness_m / 2,
        min(data.start_y, data.end_y) - thickness_m / 2,
        max(data.start_x, data.end_x) + thickness_m / 2,
        max(data.start_y, data.end_y) + thickness_m / 2
    )
    
    wall = SpatialWall(
        project_id=project_id,
        geometry=from_shape(polygon, srid=4326),
        thickness_mm=data.thickness_mm,
        height_mm=data.height_mm,
        wall_type_name=data.wall_type_name,
        layer="L2_CONFIRMED",
        status="manual",
        edited_by_user=True,
    )
    
    db.add(wall)
    await db.commit()
    await db.refresh(wall)
    
    return wall


@router.post("/projects/{project_id}/manual/slab", response_model=SpatialSlabResponse)
async def create_manual_slab(
    project_id: UUID,
    data: ManualSlabCreate,
    db: AsyncSession = Depends(get_db)
) -> SpatialSlabResponse:
    """
    スラブを手動で追加
    """
    polygon = box(data.min_x, data.min_y, data.max_x, data.max_y)
    
    slab = SpatialSlab(
        project_id=project_id,
        geometry=from_shape(polygon, srid=4326),
        thickness_mm=data.thickness_mm,
        slab_type_name=data.slab_type_name,
        layer="L2_CONFIRMED",
        status="manual",
        edited_by_user=True,
    )
    
    db.add(slab)
    await db.commit()
    await db.refresh(slab)
    
    return slab


@router.put("/projects/{project_id}/elements/{element_type}/{element_id}")
async def update_element(
    project_id: UUID,
    element_type: Literal["column", "beam", "wall", "slab"],
    element_id: int,
    data: ElementUpdateRequest,
    db: AsyncSession = Depends(get_db)
) -> Dict[str, Any]:
    """
    部材の属性を更新
    """
    model_map = {
        "column": SpatialColumn,
        "beam": SpatialBeam,
        "wall": SpatialWall,
        "slab": SpatialSlab,
    }
    
    model_class = model_map.get(element_type)
    if not model_class:
        raise HTTPException(status_code=400, detail="Invalid element_type")
    
    query = select(model_class).where(
        model_class.id == element_id,
        model_class.project_id == project_id
    )
    result = await db.execute(query)
    element = result.scalar_one_or_none()
    
    if not element:
        raise HTTPException(status_code=404, detail=f"{element_type} not found")
    
    # 更新
    update_data = data.model_dump(exclude_unset=True)
    for key, value in update_data.items():
        if hasattr(element, key):
            setattr(element, key, value)
    
    element.edited_by_user = True
    
    await db.commit()
    await db.refresh(element)
    
    return {"message": "Element updated successfully", "id": element_id}


@router.delete("/projects/{project_id}/elements/{element_type}/{element_id}")
async def delete_element(
    project_id: UUID,
    element_type: Literal["column", "beam", "wall", "slab"],
    element_id: int,
    db: AsyncSession = Depends(get_db)
) -> Dict[str, Any]:
    """
    部材を削除
    """
    model_map = {
        "column": SpatialColumn,
        "beam": SpatialBeam,
        "wall": SpatialWall,
        "slab": SpatialSlab,
    }
    
    model_class = model_map.get(element_type)
    if not model_class:
        raise HTTPException(status_code=400, detail="Invalid element_type")
    
    query = select(model_class).where(
        model_class.id == element_id,
        model_class.project_id == project_id
    )
    result = await db.execute(query)
    element = result.scalar_one_or_none()
    
    if not element:
        raise HTTPException(status_code=404, detail=f"{element_type} not found")
    
    await db.delete(element)
    await db.commit()
    
    return {"message": "Element deleted successfully", "id": element_id}




