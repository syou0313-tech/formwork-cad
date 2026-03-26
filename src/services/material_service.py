"""
材料マスタサービス

材料マスタのビジネスロジック
"""
from sqlalchemy.orm import Session
from typing import List, Optional

from src.db.models import Material
from src.schemas.material import MaterialCreate, MaterialUpdate


def create_material(db: Session, material_in: MaterialCreate) -> Material:
    """材料マスタを作成"""
    data = material_in.model_dump()
    
    # 実質単価の計算
    if data.get("reuse_count", 0) > 0:
        data["actual_unit_price"] = data["unit_price"] / data["reuse_count"]
    else:
        data["actual_unit_price"] = data["unit_price"]
        
    db_material = Material(**data)
    db.add(db_material)
    db.commit()
    db.refresh(db_material)
    return db_material


def get_materials(db: Session, active_only: bool = True, skip: int = 0, limit: int = 100) -> List[Material]:
    """材料マスタ一覧を取得"""
    query = db.query(Material)
    if active_only:
        query = query.filter(Material.is_active == True)
    
    materials = query.offset(skip).limit(limit).all()
    
    # 在庫引当計算 (簡易版)
    # TODO: プロジェクトステータスによる絞り込み
    for m in materials:
        reserved = sum(item.quantity for item in m.estimation_items)
        m.reserved_quantity = float(reserved)
        m.available_quantity = float(m.stock_quantity) - m.reserved_quantity
        
    return materials


def get_material(db: Session, material_id: int) -> Optional[Material]:
    """材料マスタ詳細を取得"""
    m = db.query(Material).filter(Material.id == material_id).first()
    if m:
        reserved = sum(item.quantity for item in m.estimation_items)
        m.reserved_quantity = float(reserved)
        m.available_quantity = float(m.stock_quantity) - m.reserved_quantity
    return m


def update_material(db: Session, material_id: int, material_in: MaterialUpdate) -> Optional[Material]:
    """材料マスタを更新"""
    db_material = get_material(db, material_id)
    if not db_material:
        return None
    
    update_data = material_in.model_dump(exclude_unset=True)
    
    for field, value in update_data.items():
        setattr(db_material, field, value)
    
    # 実質単価の再計算
    # 注意: ここでは既存の unit_price や reuse_count が変更されていない場合でも
    # 常に再計算するか、あるいは変更があった場合のみするか。
    # ここではシンプルに常に最新の値で計算する
    if db_material.reuse_count and db_material.reuse_count > 0:
        db_material.actual_unit_price = db_material.unit_price / db_material.reuse_count
    else:
        db_material.actual_unit_price = db_material.unit_price
        
    db.add(db_material)
    db.commit()
    db.refresh(db_material)
    return db_material


def deactivate_material(db: Session, material_id: int) -> bool:
    """材料マスタを無効化（論理削除）"""
    db_material = get_material(db, material_id)
    if not db_material:
        return False
        
    db_material.is_active = False
    db.add(db_material)
    db.commit()
    return True
