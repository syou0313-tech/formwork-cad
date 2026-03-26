"""
労務種別マスタサービス

労務種別マスタのビジネスロジック
"""
from sqlalchemy.orm import Session
from typing import List, Optional

from src.db.models import LaborType
from src.schemas.labor import LaborTypeCreate, LaborTypeUpdate


def create_labor_type(db: Session, labor_in: LaborTypeCreate) -> LaborType:
    """労務種別マスタを作成"""
    db_labor = LaborType(
        name=labor_in.name,
        daily_wage=labor_in.daily_wage,
        skill_level=labor_in.skill_level
    )
    db.add(db_labor)
    db.commit()
    db.refresh(db_labor)
    return db_labor


def get_labor_types(db: Session, active_only: bool = True, skip: int = 0, limit: int = 100) -> List[LaborType]:
    """労務種別マスタ一覧を取得"""
    query = db.query(LaborType)
    if active_only:
        query = query.filter(LaborType.is_active == True)
    return query.offset(skip).limit(limit).all()


def get_labor_type(db: Session, labor_id: int) -> Optional[LaborType]:
    """労務種別マスタ詳細を取得"""
    return db.query(LaborType).filter(LaborType.id == labor_id).first()


def update_labor_type(db: Session, labor_id: int, labor_in: LaborTypeUpdate) -> Optional[LaborType]:
    """労務種別マスタを更新"""
    db_labor = get_labor_type(db, labor_id)
    if not db_labor:
        return None
    
    update_data = labor_in.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(db_labor, field, value)
        
    db.add(db_labor)
    db.commit()
    db.refresh(db_labor)
    return db_labor


def deactivate_labor_type(db: Session, labor_id: int) -> bool:
    """労務種別マスタを無効化（論理削除）"""
    db_labor = get_labor_type(db, labor_id)
    if not db_labor:
        return False
        
    db_labor.is_active = False
    db.add(db_labor)
    db.commit()
    return True
