"""
コンクリート種別マスタAPI

コンクリート種別のCRUD操作と体積計算のエンドポイントを提供
"""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from typing import List
from decimal import Decimal

from src.db.database import get_db
from src.db.models import ConcreteType
from src.schemas.concrete import (
    ConcreteTypeCreate,
    ConcreteTypeUpdate,
    ConcreteTypeResponse,
    VolumeCalculationRequest,
    VolumeCalculationResponse
)
from src.services.concrete_service import ConcreteVolumeCalculator

router = APIRouter()


@router.get("/", response_model=List[ConcreteTypeResponse])
async def get_concrete_types(
    is_active: bool = None,
    db: Session = Depends(get_db)
):
    """コンクリート種別一覧を取得"""
    query = db.query(ConcreteType)
    
    if is_active is not None:
        query = query.filter(ConcreteType.is_active == is_active)
    
    concrete_types = query.order_by(ConcreteType.strength_grade).all()
    return concrete_types


@router.get("/{concrete_type_id}", response_model=ConcreteTypeResponse)
async def get_concrete_type(
    concrete_type_id: int,
    db: Session = Depends(get_db)
):
    """コンクリート種別を取得"""
    concrete_type = db.query(ConcreteType).filter(ConcreteType.id == concrete_type_id).first()
    
    if not concrete_type:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"コンクリート種別ID {concrete_type_id} が見つかりません"
        )
    
    return concrete_type


@router.post("/", response_model=ConcreteTypeResponse, status_code=status.HTTP_201_CREATED)
async def create_concrete_type(
    concrete_type_data: ConcreteTypeCreate,
    db: Session = Depends(get_db)
):
    """コンクリート種別を新規作成"""
    concrete_type = ConcreteType(**concrete_type_data.model_dump())
    
    db.add(concrete_type)
    db.commit()
    db.refresh(concrete_type)
    
    return concrete_type


@router.put("/{concrete_type_id}", response_model=ConcreteTypeResponse)
async def update_concrete_type(
    concrete_type_id: int,
    concrete_type_data: ConcreteTypeUpdate,
    db: Session = Depends(get_db)
):
    """コンクリート種別を更新"""
    concrete_type = db.query(ConcreteType).filter(ConcreteType.id == concrete_type_id).first()
    
    if not concrete_type:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"コンクリート種別ID {concrete_type_id} が見つかりません"
        )
    
    # 更新
    update_data = concrete_type_data.model_dump(exclude_unset=True)
    for key, value in update_data.items():
        setattr(concrete_type, key, value)
    
    db.commit()
    db.refresh(concrete_type)
    
    return concrete_type


@router.delete("/{concrete_type_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_concrete_type(
    concrete_type_id: int,
    db: Session = Depends(get_db)
):
    """コンクリート種別を削除"""
    concrete_type = db.query(ConcreteType).filter(ConcreteType.id == concrete_type_id).first()
    
    if not concrete_type:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"コンクリート種別ID {concrete_type_id} が見つかりません"
        )
    
    db.delete(concrete_type)
    db.commit()
    
    return None


@router.post("/seed", status_code=status.HTTP_201_CREATED)
async def seed_initial_data(db: Session = Depends(get_db)):
    """初期データを投入"""
    
    # 既存データがあれば削除しない
    existing_count = db.query(ConcreteType).count()
    if existing_count > 0:
        return {
            "message": f"既に {existing_count} 件のデータが存在します。初期データ投入をスキップしました。",
            "count": existing_count
        }
    
    # 初期データ定義
    initial_data = [
        {
            "name": "普通コンクリート",
            "strength_grade": "18N",
            "slump": "18cm",
            "max_aggregate_size": 20,
            "unit_price": Decimal("12500.00"),
            "unit": "m³"
        },
        {
            "name": "普通コンクリート",
            "strength_grade": "21N",
            "slump": "18cm",
            "max_aggregate_size": 20,
            "unit_price": Decimal("13000.00"),
            "unit": "m³"
        },
        {
            "name": "普通コンクリート",
            "strength_grade": "24N",
            "slump": "18cm",
            "max_aggregate_size": 20,
            "unit_price": Decimal("13500.00"),
            "unit": "m³"
        },
        {
            "name": "普通コンクリート",
            "strength_grade": "27N",
            "slump": "18cm",
            "max_aggregate_size": 20,
            "unit_price": Decimal("14000.00"),
            "unit": "m³"
        },
        {
            "name": "高強度コンクリート",
            "strength_grade": "30N",
            "slump": "18cm",
            "max_aggregate_size": 20,
            "unit_price": Decimal("15000.00"),
            "unit": "m³"
        },
        {
            "name": "高強度コンクリート",
            "strength_grade": "36N",
            "slump": "18cm",
            "max_aggregate_size": 20,
            "unit_price": Decimal("16500.00"),
            "unit": "m³"
        }
    ]
    
    # データ投入
    for data in initial_data:
        concrete_type = ConcreteType(**data)
        db.add(concrete_type)
    
    db.commit()
    
    return {
        "message": "初期データを投入しました",
        "count": len(initial_data)
    }


@router.post("/calculate-volume", response_model=VolumeCalculationResponse)
async def calculate_concrete_volume(request: VolumeCalculationRequest):
    """コンクリート体積を計算"""
    
    try:
        # 体積計算
        volume, formula = ConcreteVolumeCalculator.calculate_volume(
            formwork_type_code=request.formwork_type_code,
            dimensions=request.dimensions,
            thickness=request.thickness
        )
        
        # ロス率適用
        concrete_quantity = ConcreteVolumeCalculator.apply_loss_rate(
            volume=volume,
            loss_rate=request.loss_rate
        )
        
        return VolumeCalculationResponse(
            formwork_type_code=request.formwork_type_code,
            dimensions=request.dimensions,
            thickness=request.thickness,
            volume=volume,
            concrete_quantity=concrete_quantity,
            loss_rate=request.loss_rate,
            formula_used=formula
        )
        
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"体積計算中にエラーが発生しました: {str(e)}"
        )
