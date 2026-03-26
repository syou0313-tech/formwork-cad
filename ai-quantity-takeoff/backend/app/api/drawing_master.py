"""
図面マスタAPI
通り芯マスタ、縮尺マスタ、部材配置マスタを管理
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete
from sqlalchemy.orm import selectinload
from typing import List, Optional
from pydantic import BaseModel, Field
from uuid import UUID
import math

from app.db.database import get_db
from app.models.spatial import DrawingGridMaster, DrawingScaleMaster, MemberPlacementMaster


router = APIRouter()


# ============================================================
# Pydantic スキーマ
# ============================================================

class GridCreate(BaseModel):
    """通り芯作成リクエスト"""
    grid_name: str = Field(..., description="通り芯名（X1, Y2等）")
    direction: str = Field(..., description="'horizontal' or 'vertical'")
    position_mm: float = Field(..., description="基準点からの距離(mm)")
    pixel_position: Optional[float] = Field(None, description="図面上のピクセル位置")
    detected_by_ai: bool = False
    ai_confidence: Optional[float] = None


class GridResponse(BaseModel):
    """通り芯レスポンス"""
    id: int
    drawing_id: UUID
    grid_name: str
    direction: str
    position_mm: float
    pixel_position: Optional[float]
    detected_by_ai: bool
    ai_confidence: Optional[float]
    verified_by_user: bool

    class Config:
        from_attributes = True


class GridBulkCreate(BaseModel):
    """通り芯一括作成"""
    grids: List[GridCreate]


class ScaleCreate(BaseModel):
    """縮尺作成/更新リクエスト"""
    scale_ratio: int = Field(100, description="縮尺 (100 = 1:100)")
    dpi: int = Field(150, description="図面DPI")
    calibration_point1_pixel: Optional[List[float]] = Field(None, description="[x, y]")
    calibration_point1_real_mm: Optional[List[float]] = Field(None, description="[x, y]")
    calibration_point2_pixel: Optional[List[float]] = Field(None, description="[x, y]")
    calibration_point2_real_mm: Optional[List[float]] = Field(None, description="[x, y]")


class ScaleResponse(BaseModel):
    """縮尺レスポンス"""
    id: int
    drawing_id: UUID
    scale_ratio: int
    dpi: int
    mm_per_pixel: float
    pixel_per_meter: float
    calibration_point1_pixel: Optional[List[float]]
    calibration_point1_real_mm: Optional[List[float]]
    calibration_point2_pixel: Optional[List[float]]
    calibration_point2_real_mm: Optional[List[float]]
    verified_by_user: bool

    class Config:
        from_attributes = True


class MemberPlacementCreate(BaseModel):
    """部材配置作成リクエスト"""
    member_id: str = Field(..., description="部材固有ID（C1, B1等）")
    member_type: str = Field(..., description="column, beam, wall, slab")
    member_name: Optional[str] = None
    grid_x: Optional[str] = None
    grid_y: Optional[str] = None
    offset_x_mm: float = 0
    offset_y_mm: float = 0
    start_grid_x: Optional[str] = None
    start_grid_y: Optional[str] = None
    end_grid_x: Optional[str] = None
    end_grid_y: Optional[str] = None
    width_mm: Optional[float] = None
    depth_mm: Optional[float] = None
    height_mm: Optional[float] = None
    floor: Optional[str] = None
    z_offset_mm: float = 0
    detected_by_ai: bool = False
    ai_confidence: Optional[float] = None


class MemberPlacementResponse(BaseModel):
    """部材配置レスポンス"""
    id: int
    drawing_id: UUID
    project_id: UUID
    member_id: str
    member_type: str
    member_name: Optional[str]
    grid_x: Optional[str]
    grid_y: Optional[str]
    offset_x_mm: float
    offset_y_mm: float
    start_grid_x: Optional[str]
    start_grid_y: Optional[str]
    end_grid_x: Optional[str]
    end_grid_y: Optional[str]
    width_mm: Optional[float]
    depth_mm: Optional[float]
    height_mm: Optional[float]
    floor: Optional[str]
    z_offset_mm: float
    calculated_x_m: Optional[float]
    calculated_y_m: Optional[float]
    calculated_z_m: Optional[float]
    detected_by_ai: bool
    ai_confidence: Optional[float]
    verified_by_user: bool
    validation_status: Optional[str]
    validation_message: Optional[str]

    class Config:
        from_attributes = True


# ============================================================
# 通り芯API
# ============================================================

@router.get("/drawings/{drawing_id}/grids", response_model=List[GridResponse])
async def get_grids(drawing_id: UUID, db: AsyncSession = Depends(get_db)):
    """図面の通り芯一覧を取得"""
    result = await db.execute(
        select(DrawingGridMaster)
        .where(DrawingGridMaster.drawing_id == drawing_id)
        .order_by(DrawingGridMaster.direction, DrawingGridMaster.position_mm)
    )
    grids = result.scalars().all()
    return grids


@router.post("/drawings/{drawing_id}/grids", response_model=GridResponse)
async def create_grid(drawing_id: UUID, grid: GridCreate, db: AsyncSession = Depends(get_db)):
    """通り芯を作成"""
    db_grid = DrawingGridMaster(
        drawing_id=drawing_id,
        grid_name=grid.grid_name,
        direction=grid.direction,
        position_mm=grid.position_mm,
        pixel_position=grid.pixel_position,
        detected_by_ai=grid.detected_by_ai,
        ai_confidence=grid.ai_confidence,
        verified_by_user=not grid.detected_by_ai  # 手動入力は自動的にverified
    )
    db.add(db_grid)
    await db.flush()
    await db.refresh(db_grid)
    return db_grid


@router.post("/drawings/{drawing_id}/grids/bulk", response_model=List[GridResponse])
async def create_grids_bulk(drawing_id: UUID, data: GridBulkCreate, db: AsyncSession = Depends(get_db)):
    """通り芯を一括作成"""
    created_grids = []
    for grid in data.grids:
        db_grid = DrawingGridMaster(
            drawing_id=drawing_id,
            grid_name=grid.grid_name,
            direction=grid.direction,
            position_mm=grid.position_mm,
            pixel_position=grid.pixel_position,
            detected_by_ai=grid.detected_by_ai,
            ai_confidence=grid.ai_confidence,
            verified_by_user=not grid.detected_by_ai
        )
        db.add(db_grid)
        created_grids.append(db_grid)
    
    await db.flush()
    for grid in created_grids:
        await db.refresh(grid)
    
    return created_grids


@router.put("/drawings/{drawing_id}/grids/{grid_id}/verify")
async def verify_grid(drawing_id: UUID, grid_id: int, db: AsyncSession = Depends(get_db)):
    """通り芯を検証済みにマーク"""
    result = await db.execute(
        select(DrawingGridMaster)
        .where(DrawingGridMaster.id == grid_id)
        .where(DrawingGridMaster.drawing_id == drawing_id)
    )
    grid = result.scalar_one_or_none()
    
    if not grid:
        raise HTTPException(status_code=404, detail="Grid not found")
    
    grid.verified_by_user = True
    await db.flush()
    
    return {"status": "verified", "grid_id": grid_id}


@router.delete("/drawings/{drawing_id}/grids/{grid_id}")
async def delete_grid(drawing_id: UUID, grid_id: int, db: AsyncSession = Depends(get_db)):
    """通り芯を削除"""
    result = await db.execute(
        delete(DrawingGridMaster)
        .where(DrawingGridMaster.id == grid_id)
        .where(DrawingGridMaster.drawing_id == drawing_id)
    )
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="Grid not found")
    
    return {"status": "deleted", "grid_id": grid_id}


# ============================================================
# 縮尺API
# ============================================================

def calculate_scale_values(scale_ratio: int, dpi: int):
    """縮尺値を計算"""
    # 1インチ = 25.4mm
    MM_PER_INCH = 25.4
    
    # 1ピクセルあたりの実寸(mm)
    # DPIピクセル = 1インチ = 25.4mm（図面上）
    # 図面上の25.4mmは実寸で25.4mm * scale_ratio
    mm_per_pixel = (MM_PER_INCH / dpi) * scale_ratio
    
    # 1メートル = 何ピクセル
    pixel_per_meter = 1000 / mm_per_pixel
    
    return mm_per_pixel, pixel_per_meter


@router.get("/drawings/{drawing_id}/scale", response_model=ScaleResponse)
async def get_scale(drawing_id: UUID, db: AsyncSession = Depends(get_db)):
    """図面の縮尺を取得"""
    result = await db.execute(
        select(DrawingScaleMaster)
        .where(DrawingScaleMaster.drawing_id == drawing_id)
    )
    scale = result.scalar_one_or_none()
    
    if not scale:
        raise HTTPException(status_code=404, detail="Scale not configured for this drawing")
    
    return scale


@router.post("/drawings/{drawing_id}/scale", response_model=ScaleResponse)
async def create_or_update_scale(drawing_id: UUID, data: ScaleCreate, db: AsyncSession = Depends(get_db)):
    """図面の縮尺を作成/更新"""
    
    # 縮尺値を計算
    mm_per_pixel, pixel_per_meter = calculate_scale_values(data.scale_ratio, data.dpi)
    
    # キャリブレーション2点から計算する場合
    if (data.calibration_point1_pixel and data.calibration_point2_pixel and
        data.calibration_point1_real_mm and data.calibration_point2_real_mm):
        
        # ピクセル距離
        px1 = data.calibration_point1_pixel
        px2 = data.calibration_point2_pixel
        pixel_dist = math.sqrt((px2[0] - px1[0])**2 + (px2[1] - px1[1])**2)
        
        # 実距離(mm)
        mm1 = data.calibration_point1_real_mm
        mm2 = data.calibration_point2_real_mm
        real_dist = math.sqrt((mm2[0] - mm1[0])**2 + (mm2[1] - mm1[1])**2)
        
        if pixel_dist > 0:
            mm_per_pixel = real_dist / pixel_dist
            pixel_per_meter = 1000 / mm_per_pixel
    
    # 既存レコードを検索
    result = await db.execute(
        select(DrawingScaleMaster)
        .where(DrawingScaleMaster.drawing_id == drawing_id)
    )
    existing = result.scalar_one_or_none()
    
    if existing:
        # 更新
        existing.scale_ratio = data.scale_ratio
        existing.dpi = data.dpi
        existing.mm_per_pixel = mm_per_pixel
        existing.pixel_per_meter = pixel_per_meter
        existing.calibration_point1_pixel = data.calibration_point1_pixel
        existing.calibration_point1_real_mm = data.calibration_point1_real_mm
        existing.calibration_point2_pixel = data.calibration_point2_pixel
        existing.calibration_point2_real_mm = data.calibration_point2_real_mm
        existing.verified_by_user = True
        await db.flush()
        await db.refresh(existing)
        return existing
    else:
        # 新規作成
        db_scale = DrawingScaleMaster(
            drawing_id=drawing_id,
            scale_ratio=data.scale_ratio,
            dpi=data.dpi,
            mm_per_pixel=mm_per_pixel,
            pixel_per_meter=pixel_per_meter,
            calibration_point1_pixel=data.calibration_point1_pixel,
            calibration_point1_real_mm=data.calibration_point1_real_mm,
            calibration_point2_pixel=data.calibration_point2_pixel,
            calibration_point2_real_mm=data.calibration_point2_real_mm,
            verified_by_user=True
        )
        db.add(db_scale)
        await db.flush()
        await db.refresh(db_scale)
        return db_scale


# ============================================================
# 部材配置API
# ============================================================

@router.get("/drawings/{drawing_id}/members", response_model=List[MemberPlacementResponse])
async def get_members(
    drawing_id: UUID,
    member_type: Optional[str] = None,
    db: AsyncSession = Depends(get_db)
):
    """図面の部材配置一覧を取得"""
    query = select(MemberPlacementMaster).where(MemberPlacementMaster.drawing_id == drawing_id)
    
    if member_type:
        query = query.where(MemberPlacementMaster.member_type == member_type)
    
    result = await db.execute(query.order_by(MemberPlacementMaster.member_type, MemberPlacementMaster.member_id))
    members = result.scalars().all()
    return members


@router.post("/drawings/{drawing_id}/members", response_model=MemberPlacementResponse)
async def create_member(
    drawing_id: UUID,
    project_id: UUID,
    member: MemberPlacementCreate,
    db: AsyncSession = Depends(get_db)
):
    """部材配置を作成"""
    
    # 3D座標を計算
    calc_x, calc_y, calc_z = await calculate_3d_position(drawing_id, member, db)
    
    db_member = MemberPlacementMaster(
        drawing_id=drawing_id,
        project_id=project_id,
        member_id=member.member_id,
        member_type=member.member_type,
        member_name=member.member_name,
        grid_x=member.grid_x,
        grid_y=member.grid_y,
        offset_x_mm=member.offset_x_mm,
        offset_y_mm=member.offset_y_mm,
        start_grid_x=member.start_grid_x,
        start_grid_y=member.start_grid_y,
        end_grid_x=member.end_grid_x,
        end_grid_y=member.end_grid_y,
        width_mm=member.width_mm,
        depth_mm=member.depth_mm,
        height_mm=member.height_mm,
        floor=member.floor,
        z_offset_mm=member.z_offset_mm,
        calculated_x_m=calc_x,
        calculated_y_m=calc_y,
        calculated_z_m=calc_z,
        detected_by_ai=member.detected_by_ai,
        ai_confidence=member.ai_confidence,
        verified_by_user=not member.detected_by_ai
    )
    db.add(db_member)
    await db.flush()
    await db.refresh(db_member)
    return db_member


async def calculate_3d_position(
    drawing_id: UUID,
    member: MemberPlacementCreate,
    db: AsyncSession
) -> tuple:
    """
    通り芯基準で3D座標を計算
    
    Returns:
        (x_m, y_m, z_m): メートル単位の座標
    """
    x_m, y_m, z_m = 0.0, 0.0, 0.0
    
    # 通り芯を取得
    result = await db.execute(
        select(DrawingGridMaster)
        .where(DrawingGridMaster.drawing_id == drawing_id)
    )
    grids = {g.grid_name: g for g in result.scalars().all()}
    
    # X方向位置を計算
    if member.grid_x and member.grid_x in grids:
        x_m = (grids[member.grid_x].position_mm + member.offset_x_mm) / 1000
    
    # Y方向位置を計算
    if member.grid_y and member.grid_y in grids:
        y_m = (grids[member.grid_y].position_mm + member.offset_y_mm) / 1000
    
    # Z方向位置を計算（階高）
    floor_heights = {
        '1F': 0.0,
        '2F': 3.0,
        '3F': 6.0,
        'RF': 9.0
    }
    if member.floor and member.floor in floor_heights:
        z_m = floor_heights[member.floor] + (member.z_offset_mm / 1000)
    else:
        z_m = member.z_offset_mm / 1000
    
    return x_m, y_m, z_m


@router.put("/drawings/{drawing_id}/members/{member_id}/recalculate")
async def recalculate_member_position(
    drawing_id: UUID,
    member_id: int,
    db: AsyncSession = Depends(get_db)
):
    """部材の3D座標を再計算"""
    result = await db.execute(
        select(MemberPlacementMaster)
        .where(MemberPlacementMaster.id == member_id)
        .where(MemberPlacementMaster.drawing_id == drawing_id)
    )
    member_db = result.scalar_one_or_none()
    
    if not member_db:
        raise HTTPException(status_code=404, detail="Member not found")
    
    # 座標を再計算
    member_data = MemberPlacementCreate(
        member_id=member_db.member_id,
        member_type=member_db.member_type,
        grid_x=member_db.grid_x,
        grid_y=member_db.grid_y,
        offset_x_mm=member_db.offset_x_mm,
        offset_y_mm=member_db.offset_y_mm,
        floor=member_db.floor,
        z_offset_mm=member_db.z_offset_mm
    )
    
    calc_x, calc_y, calc_z = await calculate_3d_position(drawing_id, member_data, db)
    
    member_db.calculated_x_m = calc_x
    member_db.calculated_y_m = calc_y
    member_db.calculated_z_m = calc_z
    
    await db.flush()
    
    return {
        "status": "recalculated",
        "member_id": member_id,
        "position": {"x": calc_x, "y": calc_y, "z": calc_z}
    }


# ============================================================
# バリデーションAPI
# ============================================================

@router.post("/drawings/{drawing_id}/validate")
async def validate_placements(drawing_id: UUID, db: AsyncSession = Depends(get_db)):
    """部材配置のバリデーションを実行"""
    
    # 部材を取得
    result = await db.execute(
        select(MemberPlacementMaster)
        .where(MemberPlacementMaster.drawing_id == drawing_id)
    )
    members = result.scalars().all()
    
    # 通り芯を取得
    grid_result = await db.execute(
        select(DrawingGridMaster)
        .where(DrawingGridMaster.drawing_id == drawing_id)
    )
    grids = {g.grid_name: g for g in grid_result.scalars().all()}
    
    validation_results = []
    
    for member in members:
        issues = []
        
        # ルール1: 柱は通り芯交点に配置されるべき
        if member.member_type == 'column':
            if not member.grid_x or not member.grid_y:
                issues.append({
                    "type": "warning",
                    "message": "柱が通り芯に関連付けられていません"
                })
            elif member.grid_x not in grids or member.grid_y not in grids:
                issues.append({
                    "type": "error",
                    "message": f"指定された通り芯({member.grid_x}, {member.grid_y})が存在しません"
                })
        
        # ルール2: 梁は2つの通り芯を接続すべき
        if member.member_type == 'beam':
            if not member.start_grid_x or not member.end_grid_x:
                issues.append({
                    "type": "warning",
                    "message": "梁の始点・終点が通り芯に関連付けられていません"
                })
        
        # バリデーション結果を保存
        if issues:
            member.validation_status = "error" if any(i["type"] == "error" for i in issues) else "warning"
            member.validation_message = "; ".join(i["message"] for i in issues)
        else:
            member.validation_status = "valid"
            member.validation_message = None
        
        validation_results.append({
            "member_id": member.member_id,
            "status": member.validation_status,
            "issues": issues
        })
    
    await db.flush()
    
    return {
        "drawing_id": str(drawing_id),
        "total_members": len(members),
        "valid_count": sum(1 for r in validation_results if r["status"] == "valid"),
        "warning_count": sum(1 for r in validation_results if r["status"] == "warning"),
        "error_count": sum(1 for r in validation_results if r["status"] == "error"),
        "results": validation_results
    }
