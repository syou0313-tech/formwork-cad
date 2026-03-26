"""
計算差異検出API

2種類の計算方式（Shapely/PostGIS）の結果を比較し、
差異を検出するエンドポイント。
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from typing import List, Optional, Dict, Any
from pydantic import BaseModel, Field
from uuid import UUID
from datetime import datetime

from app.db.database import get_db
from app.services.calculation_diff_detector import (
    CalculationDifferenceDetector,
    DifferenceReport,
    DifferenceDetail
)
from app.services.spatial_calculator import SpatialCalculator
from app.models.spatial import SpatialColumn, SpatialBeam, SpatialWall, SpatialSlab
from geoalchemy2.functions import ST_Area, ST_Perimeter


router = APIRouter()


# ============================================================
# Pydantic スキーマ
# ============================================================

class DifferenceDetailResponse(BaseModel):
    """差異詳細レスポンス"""
    member_id: str
    member_type: str
    member_name: Optional[str]
    shapely_area_sqm: Optional[float]
    postgis_area_sqm: Optional[float]
    area_diff_sqm: float
    area_diff_percent: float
    formwork_diff_sqm: float
    formwork_diff_percent: float
    status: str
    message: Optional[str]


class DifferenceReportResponse(BaseModel):
    """差異レポートレスポンス"""
    project_id: str
    calculated_at: datetime
    total_members: int
    ok_count: int
    warning_count: int
    error_count: int
    total_area_diff_sqm: float
    total_formwork_diff_sqm: float
    warning_threshold_percent: float
    error_threshold_percent: float
    details: List[DifferenceDetailResponse]


class DifferenceCheckRequest(BaseModel):
    """差異チェックリクエスト"""
    shapely_results: Optional[List[Dict[str, Any]]] = Field(
        None,
        description="geo_calc.pyの計算結果（省略時はDB内のAI検出データを使用）"
    )
    warning_threshold_percent: float = Field(1.0, description="警告閾値(%)")
    error_threshold_percent: float = Field(5.0, description="エラー閾値(%)")


# ============================================================
# API エンドポイント
# ============================================================

@router.post("/projects/{project_id}/calculation-diff", response_model=DifferenceReportResponse)
async def check_calculation_difference(
    project_id: UUID,
    request: DifferenceCheckRequest,
    db: AsyncSession = Depends(get_db)
):
    """
    2種類の計算方式の差異をチェック
    
    - **shapely_results**: AI検出直後の計算結果（省略可）
    - **warning_threshold_percent**: 警告を出す差異率
    - **error_threshold_percent**: エラーを出す差異率
    """
    
    # PostGIS計算結果を取得
    postgis_results = await _get_postgis_results(db, project_id)
    
    # Shapely結果が提供されていない場合は、PostGIS結果のみでレポート生成
    shapely_results = request.shapely_results or []
    
    # 差異検出
    detector = CalculationDifferenceDetector(
        warning_threshold_percent=request.warning_threshold_percent,
        error_threshold_percent=request.error_threshold_percent
    )
    
    report = detector.compare_results(
        shapely_results=shapely_results,
        postgis_results=postgis_results,
        project_id=str(project_id)
    )
    
    # レスポンス変換
    details_response = []
    for detail in report.details:
        details_response.append(DifferenceDetailResponse(
            member_id=detail.member_id,
            member_type=detail.member_type,
            member_name=detail.member_name,
            shapely_area_sqm=detail.shapely_result.area_sqm if detail.shapely_result else None,
            postgis_area_sqm=detail.postgis_result.area_sqm if detail.postgis_result else None,
            area_diff_sqm=detail.area_diff_sqm,
            area_diff_percent=detail.area_diff_percent,
            formwork_diff_sqm=detail.formwork_diff_sqm,
            formwork_diff_percent=detail.formwork_diff_percent,
            status=detail.status,
            message=detail.message
        ))
    
    return DifferenceReportResponse(
        project_id=report.project_id,
        calculated_at=report.calculated_at,
        total_members=report.total_members,
        ok_count=report.ok_count,
        warning_count=report.warning_count,
        error_count=report.error_count,
        total_area_diff_sqm=report.total_area_diff_sqm,
        total_formwork_diff_sqm=report.total_formwork_diff_sqm,
        warning_threshold_percent=report.warning_threshold_percent,
        error_threshold_percent=report.error_threshold_percent,
        details=details_response
    )


@router.get("/projects/{project_id}/postgis-results")
async def get_postgis_calculation_results(
    project_id: UUID,
    db: AsyncSession = Depends(get_db)
):
    """
    PostGIS計算結果を取得（単独使用可能）
    """
    results = await _get_postgis_results(db, project_id)
    
    return {
        "project_id": str(project_id),
        "total_count": len(results),
        "results": results
    }


@router.post("/projects/{project_id}/recalculate-all")
async def recalculate_all_and_check_diff(
    project_id: UUID,
    db: AsyncSession = Depends(get_db)
):
    """
    全部材を再計算し、差異レポートを生成
    
    1. spatial_calculator で全部材を再計算
    2. 差異を検出
    """
    # PostGIS再計算
    calculator = SpatialCalculator(db)
    calc_results = await calculator.calculate_net_geometries(str(project_id))
    
    # 計算後の結果を取得
    postgis_results = await _get_postgis_results(db, project_id)
    
    return {
        "project_id": str(project_id),
        "recalculation": calc_results,
        "results": postgis_results
    }


async def _get_postgis_results(db: AsyncSession, project_id: UUID) -> List[Dict[str, Any]]:
    """PostGIS計算結果を取得"""
    results = []
    
    # 柱
    cols = await db.execute(
        select(SpatialColumn).where(SpatialColumn.project_id == project_id)
    )
    for col in cols.scalars().all():
        results.append({
            "id": col.id,
            "member_id": f"C{col.id}",
            "type": "column",
            "name": col.column_type_name,
            "width_mm": col.width_mm,
            "depth_mm": col.depth_mm,
            "height_mm": col.height_mm,
            "gross_volume_m3": col.gross_volume_m3,
            "net_volume_m3": col.net_volume_m3,
            "formwork_area_sqm": col.formwork_area_sqm
        })
    
    # 梁
    beams = await db.execute(
        select(SpatialBeam).where(SpatialBeam.project_id == project_id)
    )
    for beam in beams.scalars().all():
        results.append({
            "id": beam.id,
            "member_id": f"B{beam.id}",
            "type": "beam",
            "name": beam.beam_type_name,
            "width_mm": beam.width_mm,
            "height_mm": beam.height_mm,
            "length_mm": beam.length_mm,
            "gross_volume_m3": beam.gross_volume_m3,
            "net_volume_m3": beam.net_volume_m3,
            "formwork_area_sqm": beam.formwork_area_sqm
        })
    
    # 壁
    walls = await db.execute(
        select(SpatialWall).where(SpatialWall.project_id == project_id)
    )
    for wall in walls.scalars().all():
        results.append({
            "id": wall.id,
            "member_id": f"W{wall.id}",
            "type": "wall",
            "name": wall.wall_type_name,
            "thickness_mm": wall.thickness_mm,
            "height_mm": wall.height_mm,
            "gross_area_sqm": wall.gross_area_sqm,
            "net_area_sqm": wall.net_area_sqm,
            "deduction_area_sqm": wall.deduction_area_sqm,
            "gross_volume_m3": wall.gross_volume_m3,
            "net_volume_m3": wall.net_volume_m3,
            "formwork_area_sqm": wall.formwork_area_sqm
        })
    
    # スラブ
    slabs = await db.execute(
        select(SpatialSlab).where(SpatialSlab.project_id == project_id)
    )
    for slab in slabs.scalars().all():
        results.append({
            "id": slab.id,
            "member_id": f"S{slab.id}",
            "type": "slab",
            "name": slab.slab_type_name,
            "thickness_mm": slab.thickness_mm,
            "gross_area_sqm": slab.gross_area_sqm,
            "net_area_sqm": slab.net_area_sqm,
            "deduction_area_sqm": slab.deduction_area_sqm,
            "gross_volume_m3": slab.gross_volume_m3,
            "net_volume_m3": slab.net_volume_m3,
            "formwork_area_sqm": slab.formwork_area_sqm
        })
    
    return results
