"""
積算計算サービス

積算データの計算ロジックを提供
"""
from sqlalchemy.orm import Session
from decimal import Decimal
from typing import Optional

from src.db.models import Estimation, EstimationItem
from src.schemas.calculation import CostBreakdown, TaxCalculation, CalculationResult


def calculate_material_cost(db: Session, estimation_id: int) -> Decimal:
    """
    材料費を計算
    
    Args:
        db: データベースセッション
        estimation_id: 積算データID
        
    Returns:
        材料費の合計
    """
    items = db.query(EstimationItem).filter(
        EstimationItem.estimation_id == estimation_id,
        EstimationItem.item_type == "material"
    ).all()
    
    total = Decimal("0.00")
    for item in items:
        total += item.amount
    
    return total


def calculate_labor_cost(db: Session, estimation_id: int) -> Decimal:
    """
    労務費を計算
    
    Args:
        db: データベースセッション
        estimation_id: 積算データID
        
    Returns:
        労務費の合計
    """
    items = db.query(EstimationItem).filter(
        EstimationItem.estimation_id == estimation_id,
        EstimationItem.item_type == "labor"
    ).all()
    
    total = Decimal("0.00")
    for item in items:
        total += item.amount
    
    return total


def calculate_overhead_cost(
    material_cost: Decimal, 
    labor_cost: Decimal, 
    overhead_rate: Decimal = Decimal("10.00")
) -> Decimal:
    """
    諸経費を計算
    
    Args:
        material_cost: 材料費
        labor_cost: 労務費
        overhead_rate: 諸経費率(%)
        
    Returns:
        諸経費
    """
    base_cost = material_cost + labor_cost
    overhead = base_cost * (overhead_rate / Decimal("100.00"))
    return overhead.quantize(Decimal("0.01"))


def calculate_tax(
    taxable_amount: Decimal, 
    tax_rate: Decimal = Decimal("10.00")
) -> Decimal:
    """
    消費税を計算
    
    Args:
        taxable_amount: 課税対象額
        tax_rate: 消費税率(%)
        
    Returns:
        消費税額
    """
    tax = taxable_amount * (tax_rate / Decimal("100.00"))
    return tax.quantize(Decimal("0.01"))


def calculate_total(
    material_cost: Decimal,
    labor_cost: Decimal,
    overhead_cost: Decimal,
    tax_amount: Decimal
) -> Decimal:
    """
    合計金額を計算
    
    Args:
        material_cost: 材料費
        labor_cost: 労務費
        overhead_cost: 諸経費
        tax_amount: 消費税額
        
    Returns:
        合計金額
    """
    return material_cost + labor_cost + overhead_cost + tax_amount


def recalculate_estimation(
    db: Session, 
    estimation_id: int,
    tax_rate: Optional[Decimal] = None,
    overhead_rate: Optional[Decimal] = None
) -> CalculationResult:
    """
    積算データを再計算
    
    Args:
        db: データベースセッション
        estimation_id: 積算データID
        tax_rate: 消費税率(%) - 指定しない場合は積算データの設定値を使用
        overhead_rate: 諸経費率(%) - デフォルト10%
        
    Returns:
        計算結果
    """
    # 積算データを取得
    estimation = db.query(Estimation).filter(Estimation.id == estimation_id).first()
    if not estimation:
        raise ValueError(f"Estimation with id {estimation_id} not found")
    
    # 税率の決定
    if tax_rate is None:
        tax_rate = estimation.tax_rate or Decimal("10.00")
    
    # 諸経費率の決定
    if overhead_rate is None:
        overhead_rate = Decimal("10.00")
    
    # 各明細の金額を再計算
    items = db.query(EstimationItem).filter(
        EstimationItem.estimation_id == estimation_id
    ).all()
    
    for item in items:
        item.amount = (item.quantity * item.unit_price).quantize(Decimal("0.01"))
    
    # 材料費・労務費を計算
    material_cost = calculate_material_cost(db, estimation_id)
    labor_cost = calculate_labor_cost(db, estimation_id)
    
    # 諸経費を計算
    overhead_cost = calculate_overhead_cost(material_cost, labor_cost, overhead_rate)
    
    # 小計を計算
    subtotal = material_cost + labor_cost + overhead_cost
    
    # 消費税を計算
    tax_amount = calculate_tax(subtotal, tax_rate)
    
    # 合計金額を計算
    total_amount = calculate_total(material_cost, labor_cost, overhead_cost, tax_amount)
    
    # 積算データを更新
    estimation.material_cost = material_cost
    estimation.labor_cost = labor_cost
    estimation.overhead_cost = overhead_cost
    estimation.tax_amount = tax_amount
    estimation.tax_rate = tax_rate
    estimation.total_amount = total_amount
    
    db.add(estimation)
    db.commit()
    db.refresh(estimation)
    
    # 結果を返却
    cost_breakdown = CostBreakdown(
        material_cost=material_cost,
        labor_cost=labor_cost,
        overhead_cost=overhead_cost,
        subtotal=subtotal,
        tax_amount=tax_amount,
        total_amount=total_amount
    )
    
    tax_calculation = TaxCalculation(
        tax_rate=tax_rate,
        taxable_amount=subtotal,
        tax_amount=tax_amount,
        total_with_tax=total_amount
    )
    
    return CalculationResult(
        estimation_id=estimation_id,
        cost_breakdown=cost_breakdown,
        tax_calculation=tax_calculation,
        message="計算が完了しました"
    )


def calculate_item_amount(quantity: Decimal, unit_price: Decimal) -> Decimal:
    """
    明細の金額を計算
    
    Args:
        quantity: 数量
        unit_price: 単価
        
    Returns:
        金額
    """
    amount = quantity * unit_price
    return amount.quantize(Decimal("0.01"))
