"""
積算データAPI

積算区分（Estimation）と明細（EstimationItem）のCRUD操作を提供
"""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from typing import List

from src.db.database import get_db
from src.services import estimation_service, project_service, calculation_service
from src.schemas.estimation import (
    EstimationCreate, EstimationUpdate, EstimationResponse,
    EstimationItemCreate, EstimationItemUpdate, EstimationItemResponse
)
from src.schemas.calculation import CalculationRequest, CalculationResult


router = APIRouter()


# --- Estimation (積算区分) Endpoints ---

@router.post("/projects/{project_id}/estimations", response_model=EstimationResponse, status_code=status.HTTP_201_CREATED)
def create_estimation(
    project_id: int,
    estimation_in: EstimationCreate,
    db: Session = Depends(get_db)
):
    """
    積算区分を作成
    """
    # プロジェクトの存在確認
    project = project_service.get_project_by_id(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
        
    return estimation_service.create_estimation(db, project_id, estimation_in)


@router.get("/projects/{project_id}/estimations", response_model=List[EstimationResponse])
def get_project_estimations(
    project_id: int,
    db: Session = Depends(get_db)
):
    """
    プロジェクトの積算区分一覧を取得
    """
    # プロジェクトの存在確認
    project = project_service.get_project_by_id(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
        
    return estimation_service.get_project_estimations(db, project_id)


@router.get("/estimations/{estimation_id}", response_model=EstimationResponse)
def get_estimation(
    estimation_id: int,
    db: Session = Depends(get_db)
):
    """
    積算区分詳細を取得
    """
    estimation = estimation_service.get_estimation(db, estimation_id)
    if not estimation:
        raise HTTPException(status_code=404, detail="Estimation not found")
    return estimation


@router.put("/estimations/{estimation_id}", response_model=EstimationResponse)
def update_estimation(
    estimation_id: int,
    estimation_in: EstimationUpdate,
    db: Session = Depends(get_db)
):
    """
    積算区分を更新
    """
    estimation = estimation_service.update_estimation(db, estimation_id, estimation_in)
    if not estimation:
        raise HTTPException(status_code=404, detail="Estimation not found")
    return estimation


@router.delete("/estimations/{estimation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_estimation(
    estimation_id: int,
    db: Session = Depends(get_db)
):
    """
    積算区分を削除
    """
    success = estimation_service.delete_estimation(db, estimation_id)
    if not success:
        raise HTTPException(status_code=404, detail="Estimation not found")
    return None


# --- EstimationItem (明細) Endpoints ---

@router.post("/estimations/{estimation_id}/items", response_model=EstimationItemResponse, status_code=status.HTTP_201_CREATED)
def create_estimation_item(
    estimation_id: int,
    item_in: EstimationItemCreate,
    db: Session = Depends(get_db)
):
    """
    明細を作成
    """
    # 積算区分の存在確認
    estimation = estimation_service.get_estimation(db, estimation_id)
    if not estimation:
        raise HTTPException(status_code=404, detail="Estimation not found")
        
    return estimation_service.create_estimation_item(db, estimation_id, item_in)


@router.put("/estimations/{estimation_id}/items/{item_id}", response_model=EstimationItemResponse)
def update_estimation_item(
    estimation_id: int,
    item_id: int,
    item_in: EstimationItemUpdate,
    db: Session = Depends(get_db)
):
    """
    明細を更新
    """
    # 積算区分の存在確認（整合性チェック）
    estimation = estimation_service.get_estimation(db, estimation_id)
    if not estimation:
        raise HTTPException(status_code=404, detail="Estimation not found")
        
    item = estimation_service.update_estimation_item(db, item_id, item_in)
    if not item:
        raise HTTPException(status_code=404, detail="Estimation Item not found")
    return item


@router.delete("/estimations/{estimation_id}/items/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_estimation_item(
    estimation_id: int,
    item_id: int,
    db: Session = Depends(get_db)
):
    """
    明細を削除
    """
    # 積算区分の存在確認
    estimation = estimation_service.get_estimation(db, estimation_id)
    if not estimation:
        raise HTTPException(status_code=404, detail="Estimation not found")
        
    success = estimation_service.delete_estimation_item(db, item_id)
    if not success:
        raise HTTPException(status_code=404, detail="Estimation Item not found")
    return None


# --- Calculation (計算) Endpoints ---

@router.post("/estimations/{estimation_id}/calculate", response_model=CalculationResult)
def calculate_estimation(
    estimation_id: int,
    request: CalculationRequest = None,
    db: Session = Depends(get_db)
):
    """
    積算データを再計算
    
    材料費、労務費、諸経費、消費税を自動計算し、積算データを更新します。
    """
    # 積算区分の存在確認
    estimation = estimation_service.get_estimation(db, estimation_id)
    if not estimation:
        raise HTTPException(status_code=404, detail="Estimation not found")
    
    # 計算パラメータの取得
    tax_rate = request.tax_rate if request else None
    overhead_rate = request.overhead_rate if request else None
    
    try:
        # Phase 18: 在庫引き当てロジックを使用
        updated_est = estimation_service.recalculate_estimation_with_stock(db, estimation_id)
        
        # CalculationResult形式に変換して返却
        from src.schemas.calculation import CostBreakdown, TaxCalculation
        
        # 小計計算 (簡易) - 本当はServiceから返すべきだがここで計算
        subtotal = updated_est.material_cost + updated_est.labor_cost # + overhead
        if hasattr(updated_est, 'overhead_cost') and updated_est.overhead_cost:
            subtotal += updated_est.overhead_cost
            
        return CalculationResult(
            estimation_id=estimation_id,
            cost_breakdown=CostBreakdown(
                material_cost=updated_est.material_cost,
                labor_cost=updated_est.labor_cost,
                overhead_cost=updated_est.overhead_cost or 0,
                subtotal=subtotal,
                tax_amount=updated_est.tax_amount or 0,
                total_amount=updated_est.total_amount
            ),
            tax_calculation=TaxCalculation(
                tax_rate=updated_est.tax_rate or 10.0,
                taxable_amount=subtotal,
                tax_amount=updated_est.tax_amount or 0,
                total_with_tax=updated_est.total_amount
            ),
            message="在庫引き当て・計算が完了しました"
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Calculation error: {str(e)}")
