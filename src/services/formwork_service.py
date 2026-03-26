"""
型枠工事専用サービス

型枠部位タイプ、歩掛マスタ、面積計算、材料転用履歴のビジネスロジックを提供
"""
from sqlalchemy.orm import Session, joinedload
from decimal import Decimal
from typing import List, Optional, Dict, Any

from src.db.models import FormworkType, LaborProductivity, MaterialReuseHistory
from src.schemas.formwork import (
    FormworkTypeCreate, FormworkTypeUpdate,
    LaborProductivityCreate, LaborProductivityUpdate,
    MaterialReuseHistoryCreate, MaterialReuseHistoryUpdate,
    AreaCalculationRequest, AreaCalculationResponse
)


# ========== 型枠部位タイプ ==========

def create_formwork_type(db: Session, formwork_in: FormworkTypeCreate) -> FormworkType:
    """型枠部位タイプを作成"""
    formwork = FormworkType(**formwork_in.model_dump())
    db.add(formwork)
    db.commit()
    db.refresh(formwork)
    return formwork


def get_formwork_types(db: Session, active_only: bool = True) -> List[FormworkType]:
    """型枠部位タイプ一覧を取得"""
    query = db.query(FormworkType)
    if active_only:
        query = query.filter(FormworkType.is_active == True)
    return query.all()


def get_formwork_type(db: Session, formwork_id: int) -> Optional[FormworkType]:
    """型枠部位タイプを取得"""
    return db.query(FormworkType).filter(FormworkType.id == formwork_id).first()


def update_formwork_type(
    db: Session,
    formwork_id: int,
    formwork_in: FormworkTypeUpdate
) -> Optional[FormworkType]:
    """型枠部位タイプを更新"""
    formwork = get_formwork_type(db, formwork_id)
    if not formwork:
        return None
    
    update_data = formwork_in.model_dump(exclude_unset=True)
    for key, value in update_data.items():
        setattr(formwork, key, value)
    
    db.commit()
    db.refresh(formwork)
    return formwork


def delete_formwork_type(db: Session, formwork_id: int) -> bool:
    """型枠部位タイプを削除 (無効化)"""
    formwork = get_formwork_type(db, formwork_id)
    if not formwork:
        return False
    
    # Soft delete
    formwork.is_active = False
    db.commit()
    return True


# ========== 歩掛マスタ ==========

def create_labor_productivity(
    db: Session,
    productivity_in: LaborProductivityCreate
) -> LaborProductivity:
    """歩掛マスタを作成"""
    productivity = LaborProductivity(**productivity_in.model_dump())
    db.add(productivity)
    db.commit()
    db.refresh(productivity)
    return productivity


def get_labor_productivities(
    db: Session,
    active_only: bool = True
) -> List[LaborProductivity]:
    """歩掛マスタ一覧を取得"""
    query = db.query(LaborProductivity).options(
        joinedload(LaborProductivity.formwork_type),
        joinedload(LaborProductivity.labor_type)
    )
    if active_only:
        query = query.filter(LaborProductivity.is_active == True)
    return query.all()


def get_labor_productivity(
    db: Session,
    productivity_id: int
) -> Optional[LaborProductivity]:
    """歩掛マスタを取得"""
    return db.query(LaborProductivity).filter(
        LaborProductivity.id == productivity_id
    ).first()


def update_labor_productivity(
    db: Session,
    productivity_id: int,
    productivity_in: LaborProductivityUpdate
) -> Optional[LaborProductivity]:
    """歩掛マスタを更新"""
    productivity = get_labor_productivity(db, productivity_id)
    if not productivity:
        return None
    
    update_data = productivity_in.model_dump(exclude_unset=True)
    for key, value in update_data.items():
        setattr(productivity, key, value)
    
    db.commit()
    db.refresh(productivity)
    return productivity


def delete_labor_productivity(db: Session, productivity_id: int) -> bool:
    """歩掛マスタを削除 (無効化)"""
    productivity = get_labor_productivity(db, productivity_id)
    if not productivity:
        return False
    
    # Soft delete
    productivity.is_active = False
    db.commit()
    return True


# ========== 面積計算 ==========

def calculate_formwork_area(
    db: Session,
    request: AreaCalculationRequest
) -> AreaCalculationResponse:
    """型枠の面積を計算"""
    code = request.formwork_type_code
    dims = request.dimensions
    
    # 型枠部位タイプを取得
    formwork_type = db.query(FormworkType).filter(
        FormworkType.code == code
    ).first()
    
    if not formwork_type:
        raise ValueError(f"型枠部位タイプ '{code}' が見つかりません")
    
    # 部位ごとの面積計算
    if code == "wall":
        # 壁: 長さ × 高さ × 2(両面) × 枚数
        length = Decimal(str(dims.get("length", 0)))
        height = Decimal(str(dims.get("height", 0)))
        count = int(dims.get("count", 1))
        area = length * height * Decimal("2") * Decimal(count)
        formula = f"長さ({length}m) × 高さ({height}m) × 2(両面) × 枚数({count})"
        
    elif code == "column":
        # 柱: (幅 + 奥行き) × 2 × 高さ × 本数
        width = Decimal(str(dims.get("width", 0))) / Decimal("1000")  # mm to m
        depth = Decimal(str(dims.get("depth", 0))) / Decimal("1000")  # mm to m
        height = Decimal(str(dims.get("height", 0)))
        count = int(dims.get("count", 1))
        area = (width + depth) * Decimal("2") * height * Decimal(count)
        formula = f"(幅({width}m) + 奥行き({depth}m)) × 2 × 高さ({height}m) × 本数({count})"
        
    elif code == "beam":
        # 梁: (幅 + 高さ × 2) × 長さ × 本数
        width = Decimal(str(dims.get("width", 0))) / Decimal("1000")  # mm to m
        height = Decimal(str(dims.get("height", 0))) / Decimal("1000")  # mm to m
        length = Decimal(str(dims.get("length", 0)))
        count = int(dims.get("count", 1))
        area = (width + height * Decimal("2")) * length * Decimal(count)
        formula = f"(幅({width}m) + 高さ({height}m) × 2) × 長さ({length}m) × 本数({count})"
        
    elif code == "slab":
        # スラブ: 面積
        area = Decimal(str(dims.get("area", 0)))
        formula = f"面積({area}m²)"
        
    elif code == "stairs":
        # 階段: 幅 × 長さ × 2(両面)
        width = Decimal(str(dims.get("width", 0)))
        length = Decimal(str(dims.get("length", 0)))
        area = width * length * Decimal("2")
        formula = f"幅({width}m) × 長さ({length}m) × 2(両面)"
        
    else:
        raise ValueError(f"未対応の型枠部位コード: {code}")
    
    return AreaCalculationResponse(
        formwork_type_code=code,
        dimensions=dims,
        area=area.quantize(Decimal("0.01")),
        formula_used=formula
    )


# ========== 材料転用履歴 ==========

def create_material_reuse_history(
    db: Session,
    history_in: MaterialReuseHistoryCreate
) -> MaterialReuseHistory:
    """材料転用履歴を作成"""
    history = MaterialReuseHistory(**history_in.model_dump())
    db.add(history)
    db.commit()
    db.refresh(history)
    return history


def get_material_reuse_history(
    db: Session,
    material_id: int,
    project_id: Optional[int] = None
) -> List[MaterialReuseHistory]:
    """材料の転用履歴を取得"""
    query = db.query(MaterialReuseHistory).filter(
        MaterialReuseHistory.material_id == material_id
    )
    
    if project_id:
        query = query.filter(MaterialReuseHistory.project_id == project_id)
    
    return query.order_by(MaterialReuseHistory.used_date.desc()).all()


def get_available_reusable_materials(
    db: Session,
    material_id: int
) -> List[MaterialReuseHistory]:
    """転用可能な材料を取得"""
    return db.query(MaterialReuseHistory).filter(
        MaterialReuseHistory.material_id == material_id,
        MaterialReuseHistory.can_reuse == True
    ).all()


# ========== 初期データ投入 ==========

def initialize_formwork_types(db: Session):
    """型枠部位タイプの初期データを投入"""
    
    # 既存データがあれば削除しない
    existing_count = db.query(FormworkType).count()
    if existing_count > 0:
        return
    
    formwork_types = [
        {
            "name": "壁",
            "code": "wall",
            "unit": "m2",
            "calculation_formula": "長さ × 高さ × 2(両面) × 枚数",
            "required_dimensions": ["length", "height", "count"],
            "description": "壁型枠の面積計算"
        },
        {
            "name": "柱",
            "code": "column",
            "unit": "m2",
            "calculation_formula": "(幅 + 奥行き) × 2 × 高さ × 本数",
            "required_dimensions": ["width", "depth", "height", "count"],
            "description": "柱型枠の面積計算"
        },
        {
            "name": "梁",
            "code": "beam",
            "unit": "m2",
            "calculation_formula": "(幅 + 高さ × 2) × 長さ × 本数",
            "required_dimensions": ["width", "height", "length", "count"],
            "description": "梁型枠の面積計算"
        },
        {
            "name": "スラブ",
            "code": "slab",
            "unit": "m2",
            "calculation_formula": "面積",
            "required_dimensions": ["area"],
            "description": "スラブ型枠の面積計算"
        },
        {
            "name": "階段",
            "code": "stairs",
            "unit": "m2",
            "calculation_formula": "幅 × 長さ × 2(両面)",
            "required_dimensions": ["width", "length"],
            "description": "階段型枠の面積計算"
        }
    ]
    
    for data in formwork_types:
        formwork = FormworkType(**data)
        db.add(formwork)
    
    db.commit()


# ========== 型枠構成マスタ (材料分解) ==========

from src.schemas.formwork import FormworkCompositionCreate, FormworkCompositionUpdate, CompositionBreakdownRequest, BreakdownResult

def create_formwork_composition(
    db: Session,
    comp_in: FormworkCompositionCreate
) -> Any:
    """型枠構成マスタを作成"""
    from src.db.models import FormworkComposition
    comp = FormworkComposition(**comp_in.model_dump())
    db.add(comp)
    db.commit()
    db.refresh(comp)
    return comp

def get_formwork_compositions(
    db: Session,
    formwork_type_id: int
) -> List[Any]:
    """型枠構成マスタ一覧を取得"""
    from src.db.models import FormworkComposition, Material
    # Material情報を結合して取得したい場合もあるが、とりあえず単純リスト
    return db.query(FormworkComposition).filter(
        FormworkComposition.formwork_type_id == formwork_type_id
    ).all()

def delete_formwork_composition(db: Session, composition_id: int):
    """型枠構成マスタを削除"""
    from src.db.models import FormworkComposition
    comp = db.query(FormworkComposition).filter(FormworkComposition.id == composition_id).first()
    if comp:
        db.delete(comp)
        db.commit()

def calculate_material_breakdown(
    db: Session,
    request: CompositionBreakdownRequest
) -> List[BreakdownResult]:
    """
    面積から材料明細を展開する
    """
    from src.db.models import FormworkComposition, Material
    from src.schemas.formwork import BreakdownResult
    
    # 構成マスタを取得
    compositions = db.query(FormworkComposition).filter(
        FormworkComposition.formwork_type_id == request.formwork_type_id
    ).all()
    
    results = []
    base_area = Decimal(str(request.area))
    
    for comp in compositions:
        # 必要数量 = 面積 * 係数 * (1 + ロス率/100)
        
        factor = Decimal(str(comp.quantity_factor))
        loss = Decimal(str(comp.loss_rate))
        
        quantity = base_area * factor * (Decimal("1") + loss / Decimal("100"))
        
        # 材料名などの取得
        material = db.query(Material).filter(Material.id == comp.material_id).first()
        mat_name = material.name if material else "不明な材料"
        unit_price = material.unit_price if material else Decimal("0")
        unit = material.unit if material else ""
        
        results.append(BreakdownResult(
            material_id=comp.material_id,
            material_name=mat_name,
            quantity=quantity, # Pydantic側で丸めるか、ここで丸めるか
            unit=unit,
            unit_price=unit_price,
            amount=(quantity * unit_price),
            remarks=f"分解元面積: {base_area}m² (係数:{factor}, ロス:{loss}%)"
        ))
        
    return results
