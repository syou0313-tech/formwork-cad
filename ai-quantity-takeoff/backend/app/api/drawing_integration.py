"""
図面間統合API

階層マスタ・図面参照・矛盾検出を管理
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete
from typing import List, Optional, Dict, Any
from pydantic import BaseModel, Field
from uuid import UUID
from datetime import datetime

from app.db.database import get_db
from app.models.spatial import FloorMaster, DrawingReference


router = APIRouter()


# ============================================================
# Pydantic スキーマ
# ============================================================

class FloorCreate(BaseModel):
    """階層作成リクエスト"""
    floor_name: str = Field(..., description="階名（1F, 2F等）")
    floor_code: Optional[str] = None
    order_index: int = Field(0, description="並び順")
    floor_level_mm: float = Field(0, description="FL")
    floor_height_mm: float = Field(3000, description="階高")
    slab_thickness_mm: float = Field(150, description="スラブ厚")
    column_height_mm: Optional[float] = None
    beam_depth_mm: Optional[float] = None
    source_drawing_id: Optional[UUID] = None


class FloorResponse(BaseModel):
    """階層レスポンス"""
    id: int
    project_id: UUID
    floor_name: str
    floor_code: Optional[str]
    order_index: int
    floor_level_mm: float
    floor_height_mm: float
    slab_thickness_mm: float
    column_height_mm: Optional[float]
    beam_depth_mm: Optional[float]
    source_drawing_id: Optional[UUID]
    verified_by_user: bool
    
    class Config:
        from_attributes = True


class DrawingReferenceCreate(BaseModel):
    """図面参照作成リクエスト"""
    member_id: int
    member_type: str
    member_name: Optional[str] = None
    drawing_id: UUID
    drawing_type: str = Field(..., description="structural, design, section, plan")
    drawing_page: Optional[int] = None
    extracted_data: Optional[Dict[str, Any]] = None
    extraction_method: Optional[str] = None
    confidence: Optional[float] = None
    is_primary: bool = True


class DrawingReferenceResponse(BaseModel):
    """図面参照レスポンス"""
    id: int
    project_id: UUID
    member_id: int
    member_type: str
    member_name: Optional[str]
    drawing_id: UUID
    drawing_type: str
    drawing_page: Optional[int]
    extracted_data: Optional[Dict[str, Any]]
    extraction_method: Optional[str]
    confidence: Optional[float]
    is_primary: bool
    conflict_detected: bool
    conflict_details: Optional[Dict[str, Any]]
    
    class Config:
        from_attributes = True


class ConflictReport(BaseModel):
    """矛盾レポート"""
    project_id: str
    checked_at: datetime
    total_members: int
    conflict_count: int
    conflicts: List[Dict[str, Any]]


# ============================================================
# 階層マスタAPI
# ============================================================

@router.get("/projects/{project_id}/floors", response_model=List[FloorResponse])
async def get_floors(project_id: UUID, db: AsyncSession = Depends(get_db)):
    """プロジェクトの階層一覧を取得"""
    result = await db.execute(
        select(FloorMaster)
        .where(FloorMaster.project_id == project_id)
        .order_by(FloorMaster.order_index)
    )
    floors = result.scalars().all()
    return floors


@router.post("/projects/{project_id}/floors", response_model=FloorResponse)
async def create_floor(
    project_id: UUID,
    floor: FloorCreate,
    db: AsyncSession = Depends(get_db)
):
    """階層を作成"""
    db_floor = FloorMaster(
        project_id=project_id,
        floor_name=floor.floor_name,
        floor_code=floor.floor_code,
        order_index=floor.order_index,
        floor_level_mm=floor.floor_level_mm,
        floor_height_mm=floor.floor_height_mm,
        slab_thickness_mm=floor.slab_thickness_mm,
        column_height_mm=floor.column_height_mm,
        beam_depth_mm=floor.beam_depth_mm,
        source_drawing_id=floor.source_drawing_id
    )
    db.add(db_floor)
    await db.flush()
    await db.refresh(db_floor)
    return db_floor


@router.post("/projects/{project_id}/floors/bulk", response_model=List[FloorResponse])
async def create_floors_bulk(
    project_id: UUID,
    floors: List[FloorCreate],
    db: AsyncSession = Depends(get_db)
):
    """階層を一括作成（典型的な3階建て等）"""
    created = []
    for i, floor in enumerate(floors):
        db_floor = FloorMaster(
            project_id=project_id,
            floor_name=floor.floor_name,
            floor_code=floor.floor_code,
            order_index=floor.order_index or i,
            floor_level_mm=floor.floor_level_mm,
            floor_height_mm=floor.floor_height_mm,
            slab_thickness_mm=floor.slab_thickness_mm,
            column_height_mm=floor.column_height_mm,
            beam_depth_mm=floor.beam_depth_mm,
            source_drawing_id=floor.source_drawing_id
        )
        db.add(db_floor)
        created.append(db_floor)
    
    await db.flush()
    for f in created:
        await db.refresh(f)
    
    return created


@router.put("/projects/{project_id}/floors/{floor_id}", response_model=FloorResponse)
async def update_floor(
    project_id: UUID,
    floor_id: int,
    floor: FloorCreate,
    db: AsyncSession = Depends(get_db)
):
    """階層を更新"""
    result = await db.execute(
        select(FloorMaster)
        .where(FloorMaster.id == floor_id)
        .where(FloorMaster.project_id == project_id)
    )
    db_floor = result.scalar_one_or_none()
    
    if not db_floor:
        raise HTTPException(status_code=404, detail="Floor not found")
    
    db_floor.floor_name = floor.floor_name
    db_floor.floor_code = floor.floor_code
    db_floor.order_index = floor.order_index
    db_floor.floor_level_mm = floor.floor_level_mm
    db_floor.floor_height_mm = floor.floor_height_mm
    db_floor.slab_thickness_mm = floor.slab_thickness_mm
    db_floor.column_height_mm = floor.column_height_mm
    db_floor.beam_depth_mm = floor.beam_depth_mm
    db_floor.source_drawing_id = floor.source_drawing_id
    
    await db.flush()
    await db.refresh(db_floor)
    return db_floor


@router.delete("/projects/{project_id}/floors/{floor_id}")
async def delete_floor(
    project_id: UUID,
    floor_id: int,
    db: AsyncSession = Depends(get_db)
):
    """階層を削除"""
    result = await db.execute(
        delete(FloorMaster)
        .where(FloorMaster.id == floor_id)
        .where(FloorMaster.project_id == project_id)
    )
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="Floor not found")
    
    return {"status": "deleted", "floor_id": floor_id}


# ============================================================
# 図面参照API
# ============================================================

@router.get("/projects/{project_id}/drawing-references", response_model=List[DrawingReferenceResponse])
async def get_drawing_references(
    project_id: UUID,
    member_type: Optional[str] = None,
    drawing_id: Optional[UUID] = None,
    db: AsyncSession = Depends(get_db)
):
    """図面参照一覧を取得"""
    query = select(DrawingReference).where(DrawingReference.project_id == project_id)
    
    if member_type:
        query = query.where(DrawingReference.member_type == member_type)
    if drawing_id:
        query = query.where(DrawingReference.drawing_id == drawing_id)
    
    result = await db.execute(query.order_by(DrawingReference.member_type, DrawingReference.member_id))
    refs = result.scalars().all()
    return refs


@router.post("/projects/{project_id}/drawing-references", response_model=DrawingReferenceResponse)
async def create_drawing_reference(
    project_id: UUID,
    ref: DrawingReferenceCreate,
    db: AsyncSession = Depends(get_db)
):
    """図面参照を作成"""
    db_ref = DrawingReference(
        project_id=project_id,
        member_id=ref.member_id,
        member_type=ref.member_type,
        member_name=ref.member_name,
        drawing_id=ref.drawing_id,
        drawing_type=ref.drawing_type,
        drawing_page=ref.drawing_page,
        extracted_data=ref.extracted_data,
        extraction_method=ref.extraction_method,
        confidence=ref.confidence,
        is_primary=ref.is_primary
    )
    db.add(db_ref)
    await db.flush()
    await db.refresh(db_ref)
    return db_ref


# ============================================================
# 矛盾検出API
# ============================================================

@router.post("/projects/{project_id}/check-conflicts", response_model=ConflictReport)
async def check_conflicts(
    project_id: UUID,
    db: AsyncSession = Depends(get_db)
):
    """
    図面間の矛盾を検出
    
    同じ部材に対して異なる図面から異なる値が抽出された場合に警告
    """
    # 図面参照を取得
    result = await db.execute(
        select(DrawingReference)
        .where(DrawingReference.project_id == project_id)
    )
    refs = result.scalars().all()
    
    # 部材ごとにグループ化
    member_refs: Dict[str, List[DrawingReference]] = {}
    for ref in refs:
        key = f"{ref.member_type}_{ref.member_id}"
        if key not in member_refs:
            member_refs[key] = []
        member_refs[key].append(ref)
    
    conflicts = []
    
    # 複数図面から参照されている部材をチェック
    for key, member_ref_list in member_refs.items():
        if len(member_ref_list) < 2:
            continue
        
        # 抽出データを比較
        for i, ref1 in enumerate(member_ref_list):
            for ref2 in member_ref_list[i+1:]:
                if ref1.extracted_data and ref2.extracted_data:
                    diff = _compare_extracted_data(ref1.extracted_data, ref2.extracted_data)
                    if diff:
                        # 矛盾を記録
                        ref1.conflict_detected = True
                        ref2.conflict_detected = True
                        ref1.conflict_details = diff
                        ref2.conflict_details = diff
                        
                        conflicts.append({
                            "member_type": ref1.member_type,
                            "member_id": ref1.member_id,
                            "member_name": ref1.member_name,
                            "source1": {
                                "drawing_id": str(ref1.drawing_id),
                                "drawing_type": ref1.drawing_type,
                                "data": ref1.extracted_data
                            },
                            "source2": {
                                "drawing_id": str(ref2.drawing_id),
                                "drawing_type": ref2.drawing_type,
                                "data": ref2.extracted_data
                            },
                            "differences": diff
                        })
    
    await db.flush()
    
    return ConflictReport(
        project_id=str(project_id),
        checked_at=datetime.utcnow(),
        total_members=len(member_refs),
        conflict_count=len(conflicts),
        conflicts=conflicts
    )


def _compare_extracted_data(data1: Dict, data2: Dict) -> Optional[Dict]:
    """2つの抽出データを比較し、差異を返す"""
    differences = {}
    
    # 共通キーを比較
    all_keys = set(data1.keys()) | set(data2.keys())
    
    for key in all_keys:
        val1 = data1.get(key)
        val2 = data2.get(key)
        
        if val1 is None or val2 is None:
            continue
        
        # 数値の場合は許容誤差で比較
        if isinstance(val1, (int, float)) and isinstance(val2, (int, float)):
            diff_percent = abs(val1 - val2) / max(abs(val1), abs(val2), 0.001) * 100
            if diff_percent > 1.0:  # 1%以上の差異
                differences[key] = {
                    "value1": val1,
                    "value2": val2,
                    "diff_percent": round(diff_percent, 2)
                }
        elif val1 != val2:
            differences[key] = {
                "value1": val1,
                "value2": val2
            }
    
    return differences if differences else None


# ============================================================
# 3D座標計算API (階層マスタ利用)
# ============================================================

@router.get("/projects/{project_id}/floor-levels")
async def get_floor_levels(
    project_id: UUID,
    db: AsyncSession = Depends(get_db)
):
    """
    3D表示用の階層レベル情報を取得
    
    各階のFL（床レベル）とZ座標を返す
    """
    result = await db.execute(
        select(FloorMaster)
        .where(FloorMaster.project_id == project_id)
        .order_by(FloorMaster.order_index)
    )
    floors = result.scalars().all()
    
    levels = []
    for floor in floors:
        levels.append({
            "floor_name": floor.floor_name,
            "floor_level_m": floor.floor_level_mm / 1000,
            "floor_height_m": floor.floor_height_mm / 1000,
            "slab_thickness_m": floor.slab_thickness_mm / 1000,
            "column_height_m": (floor.column_height_mm or floor.floor_height_mm) / 1000,
            "beam_depth_m": (floor.beam_depth_mm or 600) / 1000
        })
    
    return {
        "project_id": str(project_id),
        "floor_count": len(levels),
        "levels": levels
    }
