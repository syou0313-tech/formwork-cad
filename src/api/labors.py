"""
労務種別マスタAPI

労務種別マスタのCRUD操作を提供
"""
from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.orm import Session
from typing import List

from src.db.database import get_db
from src.services import labor_service
from src.schemas.labor import LaborTypeCreate, LaborTypeUpdate, LaborTypeResponse


router = APIRouter()


@router.post("/", response_model=LaborTypeResponse, status_code=status.HTTP_201_CREATED)
def create_labor_type(
    labor_in: LaborTypeCreate,
    db: Session = Depends(get_db)
):
    """労務種別マスタを作成"""
    return labor_service.create_labor_type(db, labor_in)


@router.get("/", response_model=List[LaborTypeResponse])
def get_labor_types(
    active_only: bool = Query(True, description="有効なもののみ取得"),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    db: Session = Depends(get_db)
):
    """労務種別マスタ一覧を取得"""
    return labor_service.get_labor_types(db, active_only, skip, limit)


@router.get("/{labor_id}", response_model=LaborTypeResponse)
def get_labor_type(
    labor_id: int,
    db: Session = Depends(get_db)
):
    """労務種別マスタ詳細を取得"""
    labor = labor_service.get_labor_type(db, labor_id)
    if not labor:
        raise HTTPException(status_code=404, detail="Labor type not found")
    return labor


@router.put("/{labor_id}", response_model=LaborTypeResponse)
def update_labor_type(
    labor_id: int,
    labor_in: LaborTypeUpdate,
    db: Session = Depends(get_db)
):
    """労務種別マスタを更新"""
    labor = labor_service.update_labor_type(db, labor_id, labor_in)
    if not labor:
        raise HTTPException(status_code=404, detail="Labor type not found")
    return labor


@router.delete("/{labor_id}", status_code=status.HTTP_204_NO_CONTENT)
def deactivate_labor_type(
    labor_id: int,
    db: Session = Depends(get_db)
):
    """労務種別マスタを無効化（論理削除）"""
    success = labor_service.deactivate_labor_type(db, labor_id)
    if not success:
        raise HTTPException(status_code=404, detail="Labor type not found")
    return None
