"""
在庫管理APIエンドポイント
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from decimal import Decimal
from typing import List

from src.db.database import get_db
from src.services.inventory_manager import InventoryManager
from pydantic import BaseModel, Field

router = APIRouter()


# スキーマ定義
class ReserveMaterialRequest(BaseModel):
    """材料引当リクエスト"""
    material_id: int = Field(..., description="材料ID")
    quantity: Decimal = Field(..., gt=0, description="引当数量")
    estimation_id: int = Field(..., description="積算データID")
    notes: str = Field(default="", description="備考")


class ReserveMaterialResponse(BaseModel):
    """材料引当レスポンス"""
    success: bool
    material_id: int
    quantity: Decimal
    available_before: Decimal
    available_after: Decimal
    shortage: Decimal


class ReleaseMaterialRequest(BaseModel):
    """材料解放リクエスト"""
    material_id: int = Field(..., description="材料ID")
    quantity: Decimal = Field(..., gt=0, description="解放数量")
    estimation_id: int = Field(..., description="積算データID")


class LowStockMaterial(BaseModel):
    """在庫が少ない材料"""
    material_id: int
    material_name: str
    stock_quantity: Decimal
    reserved_quantity: Decimal
    available_quantity: Decimal
    availability_rate: float
    unit: str


# エンドポイント
@router.post("/inventory/reserve", response_model=ReserveMaterialResponse)
def reserve_material(
    request: ReserveMaterialRequest,
    db: Session = Depends(get_db)
):
    """
    材料を引き当てる
    
    有効在庫から指定数量を引き当てます。
    在庫が不足している場合でも引当は実行されますが、
    shortage フィールドに不足数量が返されます。
    """
    manager = InventoryManager(db)
    
    try:
        result = manager.reserve_material(
            request.material_id,
            request.quantity,
            request.estimation_id,
            request.notes
        )
        return ReserveMaterialResponse(**result)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/inventory/release")
def release_material(
    request: ReleaseMaterialRequest,
    db: Session = Depends(get_db)
):
    """
    材料引当を解放
    
    引当済みの材料を解放し、有効在庫を増やします。
    """
    manager = InventoryManager(db)
    
    try:
        result = manager.release_material(
            request.material_id,
            request.quantity,
            request.estimation_id
        )
        return result
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/inventory/reserve-estimation/{estimation_id}")
def reserve_estimation_materials(
    estimation_id: int,
    db: Session = Depends(get_db)
):
    """
    積算データの全材料を引き当てる
    
    指定された積算データに含まれる全ての材料を一括で引き当てます。
    """
    manager = InventoryManager(db)
    results = manager.reserve_estimation_materials(estimation_id)
    
    return {
        'estimation_id': estimation_id,
        'results': results,
        'total': len(results),
        'success_count': sum(1 for r in results if r.get('success', False))
    }


@router.post("/inventory/release-estimation/{estimation_id}")
def release_estimation_materials(
    estimation_id: int,
    db: Session = Depends(get_db)
):
    """
    積算データの全材料引当を解放
    
    指定された積算データに含まれる全ての材料引当を一括で解放します。
    """
    manager = InventoryManager(db)
    results = manager.release_estimation_materials(estimation_id)
    
    return {
        'estimation_id': estimation_id,
        'results': results,
        'total': len(results),
        'success_count': sum(1 for r in results if r.get('success', False))
    }


@router.get("/inventory/available/{material_id}")
def get_available_quantity(
    material_id: int,
    db: Session = Depends(get_db)
):
    """
    有効在庫数を取得
    
    有効在庫 = 在庫数 - 引当済数量
    """
    manager = InventoryManager(db)
    
    try:
        available = manager.get_available_quantity(material_id)
        return {
            'material_id': material_id,
            'available_quantity': available
        }
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/inventory/low-stock", response_model=List[LowStockMaterial])
def get_low_stock_materials(
    threshold_rate: float = 0.2,
    db: Session = Depends(get_db)
):
    """
    在庫が少ない材料を取得
    
    有効在庫/在庫数が閾値以下の材料を返します。
    
    Args:
        threshold_rate: 閾値率 (デフォルト: 0.2 = 20%)
    """
    manager = InventoryManager(db)
    materials = manager.get_low_stock_materials(Decimal(str(threshold_rate)))
    
    return materials
