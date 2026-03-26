"""
補正計算・原価計算API

既存のformwork APIとは独立した新しいAPIルーター
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from decimal import Decimal

from src.db.database import get_db
from src.services.productivity_calculator import ProductivityCalculator
from src.services.cost_calculator import CostCalculator
from src.db.models import LaborProductivity, LaborType
from src.schemas.productivity_schemas import (
    ProductivityCalculationRequest, ProductivityCalculationResponse,
    LaborCostCalculationRequest, LaborCostCalculationResponse
)

router = APIRouter()


@router.post("/productivity/calculate-adjustment", response_model=ProductivityCalculationResponse)
def calculate_productivity_adjustment(
    request: ProductivityCalculationRequest
):
    """
    歩掛の補正計算
    
    作業条件(高所、狭小、冬季など)に応じて歩掛を自動補正します。
    
    Example:
        POST /api/calculation/productivity/calculate-adjustment
        {
            "base_productivity": 0.20,
            "is_high_place": true,
            "height_meters": 8,
            "is_narrow_space": true
        }
    """
    calc = ProductivityCalculator()
    
    # 条件をDict形式に変換
    conditions = {
        'is_high_place': request.is_high_place,
        'height_meters': request.height_meters,
        'is_narrow_space': request.is_narrow_space,
        'is_winter': request.is_winter
    }
    
    if request.custom_factor is not None:
        conditions['custom_factor'] = request.custom_factor
    
    # 補正計算
    adjusted = calc.calculate_adjusted_productivity(
        request.base_productivity,
        conditions
    )
    
    # 適用された補正係数を取得
    applied_factors = {}
    
    if request.is_high_place:
        height_factor = calc._calculate_height_factor(request.height_meters)
        applied_factors['height_factor'] = height_factor
    
    if request.is_narrow_space:
        applied_factors['narrow_space_factor'] = Decimal('1.3')
    
    if request.is_winter:
        applied_factors['winter_factor'] = Decimal('1.1')
    
    if request.custom_factor is not None:
        applied_factors['custom_factor'] = Decimal(str(request.custom_factor))
    
    return ProductivityCalculationResponse(
        base_productivity=request.base_productivity,
        adjusted_productivity=adjusted,
        applied_factors=applied_factors,
        conditions=conditions
    )


@router.post("/labor-cost/calculate", response_model=LaborCostCalculationResponse)
def calculate_labor_cost(
    request: LaborCostCalculationRequest,
    db: Session = Depends(get_db)
):
    """
    労務費を計算
    
    面積、歩掛、労務種別から労務費を自動計算します。
    補正係数も自動適用されます。
    
    Example:
        POST /api/calculation/labor-cost/calculate
        {
            "area": 100,
            "productivity_id": 1,
            "labor_type_id": 1,
            "is_high_place": true,
            "height_meters": 8
        }
    """
    # 歩掛マスタ取得
    productivity = db.query(LaborProductivity).filter(
        LaborProductivity.id == request.productivity_id
    ).first()
    
    if not productivity:
        raise HTTPException(
            status_code=404,
            detail=f"Labor productivity not found: {request.productivity_id}"
        )
    
    # 労務種別取得
    labor_type = db.query(LaborType).filter(
        LaborType.id == request.labor_type_id
    ).first()
    
    if not labor_type:
        raise HTTPException(
            status_code=404,
            detail=f"Labor type not found: {request.labor_type_id}"
        )
    
    # 作業条件
    conditions = {
        'is_high_place': request.is_high_place,
        'height_meters': request.height_meters,
        'is_narrow_space': request.is_narrow_space,
        'is_winter': request.is_winter
    }
    
    # 労務費計算
    cost_calc = CostCalculator()
    result = cost_calc.calculate_labor_cost(
        request.area,
        productivity,
        labor_type,
        conditions
    )
    
    return LaborCostCalculationResponse(
        area=result['area'],
        man_days=result['man_days'],
        base_productivity=result['base_productivity'],
        adjusted_productivity=result['adjusted_productivity'],
        daily_wage=result['daily_wage'],
        actual_daily_wage=result['actual_daily_wage'],
        labor_cost=result['labor_cost'],
        labor_type_name=labor_type.name
    )
