"""
実績データ分析APIエンドポイント
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import Optional, List
from decimal import Decimal

from src.db.database import get_db
from src.services.performance_analyzer import PerformanceAnalyzer
from pydantic import BaseModel, Field

router = APIRouter()


# スキーマ定義
class ProductivityAccuracyResponse(BaseModel):
    """歩掛精度分析レスポンス"""
    project_id: int
    project_name: str
    estimated_man_days: Decimal
    actual_man_days: Decimal
    variance: Decimal
    variance_rate: float
    accuracy_grade: str
    recommendations: List[str]


class CostVarianceResponse(BaseModel):
    """原価差異分析レスポンス"""
    project_id: int
    project_name: str
    estimated_total_cost: Decimal
    actual_total_cost: Decimal
    material_cost_variance: Decimal
    labor_cost_variance: Decimal
    total_cost_variance: Decimal
    variance_rate: float
    breakdown: List[dict]


class MaterialUsageResponse(BaseModel):
    """材料使用実績レスポンス"""
    material_id: int
    material_name: str
    unit: str
    estimated_quantity: Decimal
    actual_quantity: Decimal
    variance: Decimal


class ProductivityStatisticsResponse(BaseModel):
    """歩掛統計情報レスポンス"""
    count: int
    average: Optional[Decimal]
    min: Optional[Decimal]
    max: Optional[Decimal]
    std_dev: Optional[Decimal]


# エンドポイント
@router.get("/analysis/productivity-accuracy/{project_id}", response_model=ProductivityAccuracyResponse)
def analyze_productivity_accuracy(
    project_id: int,
    db: Session = Depends(get_db)
):
    """
    歩掛精度を分析
    
    見積の歩掛と実績の歩掛を比較し、精度を評価します。
    差異率に基づいて改善提案も提供します。
    """
    analyzer = PerformanceAnalyzer(db)
    
    try:
        result = analyzer.analyze_productivity_accuracy(project_id)
        return ProductivityAccuracyResponse(**result)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/analysis/cost-variance/{project_id}", response_model=CostVarianceResponse)
def analyze_cost_variance(
    project_id: int,
    db: Session = Depends(get_db)
):
    """
    原価差異を分析
    
    見積原価と実績原価を比較し、材料費・労務費の差異を分析します。
    """
    analyzer = PerformanceAnalyzer(db)
    
    try:
        result = analyzer.analyze_cost_variance(project_id)
        return CostVarianceResponse(**result)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/analysis/material-usage/{project_id}", response_model=List[MaterialUsageResponse])
def analyze_material_usage(
    project_id: int,
    db: Session = Depends(get_db)
):
    """
    材料使用実績を分析
    
    プロジェクトで使用された材料の見積数量と実績数量を比較します。
    """
    analyzer = PerformanceAnalyzer(db)
    
    try:
        results = analyzer.analyze_material_usage(project_id)
        return [MaterialUsageResponse(**r) for r in results]
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/analysis/productivity-statistics", response_model=ProductivityStatisticsResponse)
def get_productivity_statistics(
    formwork_type_id: Optional[int] = None,
    labor_type_id: Optional[int] = None,
    db: Session = Depends(get_db)
):
    """
    歩掛の統計情報を取得
    
    指定された条件での歩掛の平均、最小、最大、標準偏差を返します。
    
    Args:
        formwork_type_id: 型枠部位ID (省略時は全体)
        labor_type_id: 労務種別ID (省略時は全体)
    """
    analyzer = PerformanceAnalyzer(db)
    
    result = analyzer.get_productivity_statistics(
        formwork_type_id=formwork_type_id,
        labor_type_id=labor_type_id
    )
    
    return ProductivityStatisticsResponse(**result)
