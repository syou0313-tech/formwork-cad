"""
型枠工事専用API (拡張版)

補正計算・労務費計算エンドポイントを追加
"""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from typing import List
from decimal import Decimal

from src.db.database import get_db
from src.services import formwork_service
from src.services.productivity_calculator import ProductivityCalculator
from src.services.cost_calculator import CostCalculator
from src.db.models import LaborProductivity, LaborType
from src.schemas.formwork import (
    FormworkTypeCreate, FormworkTypeUpdate, FormworkTypeResponse,
    LaborProductivityCreate, LaborProductivityUpdate, LaborProductivityResponse,
    MaterialReuseHistoryCreate, MaterialReuseHistoryUpdate, MaterialReuseHistoryResponse,
    AreaCalculationRequest, AreaCalculationResponse,
    FormworkCompositionCreate, FormworkCompositionUpdate, FormworkCompositionResponse,
    CompositionBreakdownRequest, BreakdownResult
)
from src.schemas.calculation import (
    ProductivityCalculationRequest, ProductivityCalculationResponse,
    LaborCostCalculationRequest, LaborCostCalculationResponse
)

router = APIRouter()

# 既存のエンドポイント (省略 - 元のformwork.pyと同じ)
# ... (型枠部位タイプ、歩掛マスタ、面積計算、材料転用履歴のCRUD)


# ========== 補正計算エンドポイント (新規) ==========

@router.post("/productivity/calculate-adjustment", response_model=ProductivityCalculationResponse)
def calculate_productivity_adjustment(
    request: ProductivityCalculationRequest
):
    """
    歩掛の補正計算
    
    作業条件(高所、狭小、冬季など)に応じて歩掛を自動補正します。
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


# ========== 既存のエンドポイント ==========

@router.post("/formwork-types", response_model=FormworkTypeResponse, status_code=status.HTTP_201_CREATED)
def create_formwork_type(
    formwork_in: FormworkTypeCreate,
    db: Session = Depends(get_db)
):
    """型枠部位タイプを作成"""
    return formwork_service.create_formwork_type(db, formwork_in)


@router.get("/formwork-types", response_model=List[FormworkTypeResponse])
def get_formwork_types(
    active_only: bool = True,
    db: Session = Depends(get_db)
):
    """型枠部位タイプ一覧を取得"""
    return formwork_service.get_formwork_types(db, active_only)


@router.get("/formwork-types/{formwork_id}", response_model=FormworkTypeResponse)
def get_formwork_type(
    formwork_id: int,
    db: Session = Depends(get_db)
):
    """型枠部位タイプ詳細を取得"""
    formwork = formwork_service.get_formwork_type(db, formwork_id)
    if not formwork:
        raise HTTPException(status_code=404, detail="Formwork type not found")
    return formwork


@router.put("/formwork-types/{formwork_id}", response_model=FormworkTypeResponse)
def update_formwork_type(
    formwork_id: int,
    formwork_in: FormworkTypeUpdate,
    db: Session = Depends(get_db)
):
    """型枠部位タイプを更新"""
    formwork = formwork_service.update_formwork_type(db, formwork_id, formwork_in)
    if not formwork:
        raise HTTPException(status_code=404, detail="Formwork type not found")
    return formwork


@router.delete("/formwork-types/{formwork_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_formwork_type(
    formwork_id: int,
    db: Session = Depends(get_db)
):
    """型枠部位タイプを削除 (無効化)"""
    success = formwork_service.delete_formwork_type(db, formwork_id)
    if not success:
        raise HTTPException(status_code=404, detail="Formwork type not found")


# ========== 歩掛マスタ ==========

@router.post("/labor-productivities", response_model=LaborProductivityResponse, status_code=status.HTTP_201_CREATED)
def create_labor_productivity(
    productivity_in: LaborProductivityCreate,
    db: Session = Depends(get_db)
):
    """歩掛マスタを作成"""
    return formwork_service.create_labor_productivity(db, productivity_in)


@router.get("/labor-productivities", response_model=List[LaborProductivityResponse])
def get_labor_productivities(
    active_only: bool = True,
    db: Session = Depends(get_db)
):
    """歩掛マスタ一覧を取得"""
    return formwork_service.get_labor_productivities(db, active_only)


@router.get("/labor-productivities/{productivity_id}", response_model=LaborProductivityResponse)
def get_labor_productivity(
    productivity_id: int,
    db: Session = Depends(get_db)
):
    """歩掛マスタ詳細を取得"""
    productivity = formwork_service.get_labor_productivity(db, productivity_id)
    if not productivity:
        raise HTTPException(status_code=404, detail="Labor productivity not found")
    return productivity


@router.put("/labor-productivities/{productivity_id}", response_model=LaborProductivityResponse)
def update_labor_productivity(
    productivity_id: int,
    productivity_in: LaborProductivityUpdate,
    db: Session = Depends(get_db)
):
    """歩掛マスタを更新"""
    productivity = formwork_service.update_labor_productivity(db, productivity_id, productivity_in)
    if not productivity:
        raise HTTPException(status_code=404, detail="Labor productivity not found")
    return productivity

@router.delete("/labor-productivities/{productivity_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_labor_productivity(
    productivity_id: int,
    db: Session = Depends(get_db)
):
    """歩掛マスタを削除 (無効化)"""
    success = formwork_service.delete_labor_productivity(db, productivity_id)
    if not success:
        raise HTTPException(status_code=404, detail="Labor productivity not found")


# ========== 面積計算 ==========

@router.post("/formwork/calculate-area", response_model=AreaCalculationResponse)
def calculate_formwork_area(
    request: AreaCalculationRequest,
    db: Session = Depends(get_db)
):
    """
    型枠の面積を計算
    
    部位タイプに応じた計算式を適用して面積を自動計算します。
    """
    try:
        return formwork_service.calculate_formwork_area(db, request)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ========== 材料転用履歴 ==========

@router.post("/material-reuse-history", response_model=MaterialReuseHistoryResponse, status_code=status.HTTP_201_CREATED)
def create_material_reuse_history(
    history_in: MaterialReuseHistoryCreate,
    db: Session = Depends(get_db)
):
    """材料転用履歴を作成"""
    return formwork_service.create_material_reuse_history(db, history_in)


@router.get("/materials/{material_id}/reuse-history", response_model=List[MaterialReuseHistoryResponse])
def get_material_reuse_history(
    material_id: int,
    project_id: int = None,
    db: Session = Depends(get_db)
):
    """材料の転用履歴を取得"""
    return formwork_service.get_material_reuse_history(db, material_id, project_id)


@router.get("/materials/{material_id}/available-reusable", response_model=List[MaterialReuseHistoryResponse])
def get_available_reusable_materials(
    material_id: int,
    db: Session = Depends(get_db)
):
    """転用可能な材料を取得"""
    return formwork_service.get_available_reusable_materials(db, material_id)


# ========== 初期データ投入 ==========

@router.post("/formwork/initialize", status_code=status.HTTP_201_CREATED)
def initialize_formwork_data(db: Session = Depends(get_db)):
    """
    型枠工事の初期データを投入
    
    型枠部位タイプ(壁、柱、梁、スラブ、階段)を登録します。
    """
    formwork_service.initialize_formwork_types(db)
    return {"message": "型枠工事の初期データを投入しました"}


# ========== 型枠構成マスタ (材料分解) ==========

@router.post("/formwork-compositions", response_model=FormworkCompositionResponse, status_code=status.HTTP_201_CREATED)
def create_formwork_composition(
    comp_in: FormworkCompositionCreate,
    db: Session = Depends(get_db)
):
    """型枠構成マスタを作成"""
    return formwork_service.create_formwork_composition(db, comp_in)

@router.get("/formwork-compositions", response_model=List[FormworkCompositionResponse])
def get_formwork_compositions(
    formwork_type_id: int,
    db: Session = Depends(get_db)
):
    """型枠構成マスタ一覧を取得"""
    return formwork_service.get_formwork_compositions(db, formwork_type_id)

@router.delete("/formwork-compositions/{composition_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_formwork_composition(
    composition_id: int,
    db: Session = Depends(get_db)
):
    """型枠構成マスタを削除"""
    formwork_service.delete_formwork_composition(db, composition_id)

@router.post("/formwork/calculate-breakdown", response_model=List[BreakdownResult])
def calculate_material_breakdown(
    request: CompositionBreakdownRequest,
    db: Session = Depends(get_db)
):
    """面積から材料明細を展開する"""
    return formwork_service.calculate_material_breakdown(db, request)
