"""
積算サービス

積算データ（Estimation）と明細（EstimationItem）のビジネスロジック
"""
from sqlalchemy.orm import Session
from sqlalchemy import func
from typing import List, Optional

from src.db.models import Estimation, EstimationItem
from src.schemas.estimation import (
    EstimationCreate, EstimationUpdate,
    EstimationItemCreate, EstimationItemUpdate
)


# --- Estimation (積算区分) Operations ---

def create_estimation(db: Session, project_id: int, estimation_in: EstimationCreate) -> Estimation:
    """積算区分を作成"""
    db_estimation = Estimation(
        project_id=project_id,
        name=estimation_in.name,
        status=estimation_in.status
    )
    db.add(db_estimation)
    db.commit()
    db.refresh(db_estimation)
    return db_estimation


def get_project_estimations(db: Session, project_id: int) -> List[Estimation]:
    """プロジェクトの積算区分一覧を取得"""
    return db.query(Estimation).filter(Estimation.project_id == project_id).all()


def get_estimation(db: Session, estimation_id: int) -> Optional[Estimation]:
    """積算区分詳細を取得"""
    return db.query(Estimation).filter(Estimation.id == estimation_id).first()


def update_estimation(db: Session, estimation_id: int, estimation_in: EstimationUpdate) -> Optional[Estimation]:
    """積算区分を更新"""
    db_estimation = get_estimation(db, estimation_id)
    if not db_estimation:
        return None
    
    update_data = estimation_in.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(db_estimation, field, value)
        
    db.add(db_estimation)
    db.commit()
    db.refresh(db_estimation)
    return db_estimation


def delete_estimation(db: Session, estimation_id: int) -> bool:
    """積算区分を削除"""
    db_estimation = get_estimation(db, estimation_id)
    if not db_estimation:
        return False
        
    db.delete(db_estimation)
    db.commit()
    return True


# --- EstimationItem (明細) Operations ---

# Helper for stock calculation
def _calculate_stock_allocation(db: Session, material_id: int, quantity: float, current_item_id: Optional[int] = None):
    from src.services import material_service
    mat = material_service.get_material(db, material_id)
    if not mat:
        return 0.0, quantity # Allocated=0, Purchase=All (Safety fallback)

    # Current generic available stock
    available_stock = mat.available_quantity # calculated property

    # If updating an existing item, we need to add back its current usage to available pool
    if current_item_id:
        current_item = db.query(EstimationItem).filter(EstimationItem.id == current_item_id).first()
        if current_item and current_item.material_id == material_id:
             # Add back what currently is "reserved" by this item
             available_stock += float(current_item.quantity)
    
    # Logic: Allocate as much as possible from available stock
    # Note: Using max(0, ...) to be safe against negative stock data
    allocatred = min(quantity, max(0.0, available_stock))
    purchase = quantity - allocatred
    
    return float(allocatred), float(purchase)


def create_estimation_item(db: Session, estimation_id: int, item_in: EstimationItemCreate) -> EstimationItem:
    """明細を作成"""
    # 在庫引き当て計算
    stock_allocated = item_in.stock_allocated
    purchase_required = item_in.purchase_required
    amount = item_in.amount

    if item_in.material_id:
        allocated, purchase = _calculate_stock_allocation(db, item_in.material_id, float(item_in.quantity))
        stock_allocated = allocated
        purchase_required = purchase
        # 金額計算: 購入分 * 単価 (在庫分は0円)
        amount = purchase_required * float(item_in.unit_price)

    db_item = EstimationItem(
        estimation_id=estimation_id,
        item_type=item_in.item_type,
        name=item_in.name,
        quantity=item_in.quantity,
        unit=item_in.unit,
        unit_price=item_in.unit_price,
        amount=amount,
        remarks=item_in.remarks,
        material_id=item_in.material_id,
        stock_allocated=stock_allocated,
        purchase_required=purchase_required
    )
    db.add(db_item)
    db.commit()
    db.refresh(db_item)
    return db_item


def get_estimation_item(db: Session, item_id: int) -> Optional[EstimationItem]:
    """明細詳細を取得"""
    return db.query(EstimationItem).filter(EstimationItem.id == item_id).first()


def update_estimation_item(db: Session, item_id: int, item_in: EstimationItemUpdate) -> Optional[EstimationItem]:
    """明細を更新"""
    db_item = get_estimation_item(db, item_id)
    if not db_item:
        return None
        
    update_data = item_in.model_dump(exclude_unset=True)
    
    # Calculate stock if quantity or material changed
    needs_calc = False
    new_qty = float(update_data.get('quantity', db_item.quantity))
    new_mat_id = update_data.get('material_id', db_item.material_id)
    new_price = float(update_data.get('unit_price', db_item.unit_price))

    if 'quantity' in update_data or 'material_id' in update_data:
        needs_calc = True
    
    if needs_calc and new_mat_id:
        allocated, purchase = _calculate_stock_allocation(db, new_mat_id, new_qty, current_item_id=item_id)
        update_data['stock_allocated'] = allocated
        update_data['purchase_required'] = purchase
        update_data['amount'] = purchase * new_price
    elif 'unit_price' in update_data and not needs_calc:
        # If only price changed, recalculate amount based on existing purchase_required
        # Wait, purchase_required might be None/0 if not previously calculated.
        # Safer to recalculate everything if possible, or just use formula
         purchase = float(db_item.purchase_required) if db_item.purchase_required is not None else float(db_item.quantity)
         update_data['amount'] = purchase * new_price

    for field, value in update_data.items():
        setattr(db_item, field, value)
        
    db.add(db_item)
    db.commit()
    db.refresh(db_item)
    return db_item


def delete_estimation_item(db: Session, item_id: int) -> bool:
    """明細を削除"""
    db_item = get_estimation_item(db, item_id)
    if not db_item:
        return False
        
    db.delete(db_item)
    db.commit()
    return True


# --- Business Logic (Phase 18) ---

def recalculate_estimation_with_stock(db: Session, estimation_id: int):
    """
    在庫引き当て計算と原価再計算を行う
    
    1. 各アイテムについて、紐づく材料の在庫を確認
    2. 在庫があれば優先的に充当 (Stock Allocated)
    3. 不足分を購入必要数 (Purchase Required) とする
    4. 金額 (Amount) = 購入必要数 * 単価 に更新
    5. 積算全体の合計金額も更新
    """
    estimation = get_estimation(db, estimation_id)
    if not estimation:
        return None
    
    # 全アイテム取得 (MaterialをJoin)
    items = db.query(EstimationItem).filter(EstimationItem.estimation_id == estimation_id).all()
    
    # 材料ごとの現在の在庫マップ作成 (id -> stock)
    # 本来はtransaction内でlockすべきだが、簡易実装
    from src.db.models import Material
    materials = db.query(Material).all()
    stock_map = {m.id: float(m.stock_quantity) for m in materials}
    
    # 材料ごとにアイテムをグループ化して処理する必要がある
    # なぜなら、同じ材料を複数の明細で使っている場合、在庫を食いつぶすから
    
    # まずアイテムを材料IDごとに整理
    items_by_material = {}
    for item in items:
        if item.item_type == 'material' and item.material_id:
            if item.material_id not in items_by_material:
                items_by_material[item.material_id] = []
            items_by_material[item.material_id].append(item)
    
    # 各材料ごとに割り当て計算
    total_material_cost = 0
    total_labor_cost = 0
    
    for material_id, item_group in items_by_material.items():
        current_stock = stock_map.get(material_id, 0.0)
        
        # 明細順（例えば登録順）に割り当て
        for item in item_group:
            qty = float(item.quantity)
            
            # 引き当て
            allocated = min(qty, current_stock)
            required = qty - allocated
            
            # 在庫消費
            current_stock -= allocated
            
            # アイテム更新
            item.stock_allocated = allocated
            item.purchase_required = required
            
            # 金額再計算 (購入分のみコスト発生)
            if item.unit_price:
                item.amount = required * float(item.unit_price)
            else:
                item.amount = 0
            
            total_material_cost += item.amount
            
    # 材料以外のアイテム（労務費など）の合計計算
    for item in items:
        if item.item_type != 'material' or not item.material_id:
            # 在庫関係ないものはそのまま加算
            if item.item_type == 'labor':
                total_labor_cost += float(item.amount or 0)
            elif item.item_type == 'material': 
                # material items without material_id (ad-hoc items)
                total_material_cost += float(item.amount or 0)
    
    # 積算ヘッダー更新
    estimation.material_cost = total_material_cost
    estimation.labor_cost = total_labor_cost
    estimation.total_amount = total_material_cost + total_labor_cost # + overhead etc.
    # 税計算など(簡易)
    estimation.tax_amount = float(estimation.total_amount) * 0.10
    
    db.commit()
    return estimation
