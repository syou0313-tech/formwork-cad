"""
転用回数とコスト計算サービス

型枠の転用回数に基づいたコスト計算を行う。

【転用回数の定義 (MLIT基準)】
- 打放しコンクリート: 1回（新品型枠必須）
- 一般階: 3回
- 基礎: 4回

【計算式】
材料費 = 面積 × (基本単価 ÷ 転用回数)
労務費 = 面積 × 施工単価
総コスト = 材料費 + 労務費
"""

from typing import Dict, Optional
from pydantic import BaseModel
from enum import Enum


class FormworkFinishType(str, Enum):
    """型枠仕上げ種別"""
    EXPOSED = "exposed"    # 打放し仕上げ
    STANDARD = "standard"  # 一般仕上げ
    HIDDEN = "hidden"      # 隠蔽部


class ReuseFactor:
    """
    型枠転用回数
    
    【積算の鬼ルール】
    - 打放し: 絶対に転用しない（品質最優先）
    - 一般: 3回まで転用可能
    - 基礎: 4回まで転用可能（単純形状のため）
    """
    EXPOSED = 1    # 打放し: 転用1回
    STANDARD = 3   # 一般: 転用3回
    FOUNDATION = 4 # 基礎: 転用4回


class FormworkUnitPrice:
    """型枠単価 (円/㎡)"""
    # 材料基本単価（新品）
    MATERIAL_BASE = 2500  # 円/㎡
    
    # 労務単価
    LABOR_COLUMN = 3500   # 柱型枠
    LABOR_BEAM = 3200     # 梁型枠
    LABOR_WALL = 2800     # 壁型枠
    LABOR_SLAB = 2500     # スラブ型枠
    LABOR_STAIR = 4500    # 階段型枠


class FormworkCostBreakdown(BaseModel):
    """型枠コスト内訳"""
    member_type: str
    gross_sqm: float
    net_sqm: float
    
    # 転用情報
    finish_type: FormworkFinishType
    reuse_factor: int
    
    # コスト計算
    material_cost: float  # 材料費
    labor_cost: float     # 労務費
    total_cost: float     # 総コスト
    
    # 単価情報
    material_unit_price: float    # 材料単価（転用後）
    labor_unit_price: float       # 労務単価


class ProjectCostSummary(BaseModel):
    """プロジェクトコスト集計"""
    project_id: str
    
    # 面積集計
    total_gross_sqm: float
    total_net_sqm: float
    
    # コスト集計
    total_material_cost: float
    total_labor_cost: float
    total_cost: float
    
    # 部材別内訳
    breakdowns: Dict[str, FormworkCostBreakdown]


class FormworkCostService:
    """
    型枠コスト計算サービス
    
    【積算の鬼ルール】
    1. 転用回数は仕上げで決まる
    2. 材料費は転用回数で割る
    3. 労務費は転用しても変わらない
    """
    
    def __init__(self):
        self.unit_prices = FormworkUnitPrice()
        self.reuse = ReuseFactor()
    
    def calculate_member_cost(
        self,
        member_type: str,
        net_sqm: float,
        finish_type: FormworkFinishType = FormworkFinishType.STANDARD,
        gross_sqm: Optional[float] = None
    ) -> FormworkCostBreakdown:
        """
        部材の型枠コストを計算
        
        Args:
            member_type: 部材種別 (column, beam, wall, slab, stair)
            net_sqm: 純面積（控除後）
            finish_type: 仕上げ種別
            gross_sqm: 粗面積（未指定時はnet_sqm）
            
        Returns:
            FormworkCostBreakdown: コスト内訳
        """
        gross_sqm = gross_sqm or net_sqm
        
        # 転用回数を決定
        reuse_factor = self._get_reuse_factor(finish_type)
        
        # 材料単価（転用回数で割る）
        material_unit_price = self.unit_prices.MATERIAL_BASE / reuse_factor
        
        # 労務単価
        labor_unit_price = self._get_labor_unit_price(member_type)
        
        # コスト計算
        material_cost = net_sqm * material_unit_price
        labor_cost = net_sqm * labor_unit_price
        total_cost = material_cost + labor_cost
        
        return FormworkCostBreakdown(
            member_type=member_type,
            gross_sqm=round(gross_sqm, 2),
            net_sqm=round(net_sqm, 2),
            finish_type=finish_type,
            reuse_factor=reuse_factor,
            material_cost=round(material_cost, 0),
            labor_cost=round(labor_cost, 0),
            total_cost=round(total_cost, 0),
            material_unit_price=round(material_unit_price, 0),
            labor_unit_price=round(labor_unit_price, 0)
        )
    
    def calculate_project_cost(
        self,
        formwork_summary: Dict,
        finish_types: Optional[Dict[str, FormworkFinishType]] = None
    ) -> ProjectCostSummary:
        """
        プロジェクト全体のコストを計算
        
        Args:
            formwork_summary: FormworkFromDBServiceの結果
            finish_types: 部材別仕上げ種別
            
        Returns:
            ProjectCostSummary: プロジェクトコスト集計
        """
        finish_types = finish_types or {}
        breakdowns = {}
        
        total_gross = 0
        total_net = 0
        total_material = 0
        total_labor = 0
        
        for member_type in ["columns", "beams", "walls", "slabs", "stairs"]:
            summary = formwork_summary.get(member_type, {})
            gross_sqm = summary.get("gross_sqm", 0)
            net_sqm = summary.get("net_sqm", 0)
            
            if net_sqm > 0:
                finish = finish_types.get(member_type, FormworkFinishType.STANDARD)
                breakdown = self.calculate_member_cost(
                    member_type=member_type[:-1],  # columns → column
                    net_sqm=net_sqm,
                    finish_type=finish,
                    gross_sqm=gross_sqm
                )
                breakdowns[member_type] = breakdown
                
                total_gross += gross_sqm
                total_net += net_sqm
                total_material += breakdown.material_cost
                total_labor += breakdown.labor_cost
        
        return ProjectCostSummary(
            project_id=formwork_summary.get("project_id", ""),
            total_gross_sqm=round(total_gross, 2),
            total_net_sqm=round(total_net, 2),
            total_material_cost=round(total_material, 0),
            total_labor_cost=round(total_labor, 0),
            total_cost=round(total_material + total_labor, 0),
            breakdowns=breakdowns
        )
    
    def _get_reuse_factor(self, finish_type: FormworkFinishType) -> int:
        """仕上げ種別から転用回数を取得"""
        if finish_type == FormworkFinishType.EXPOSED:
            return self.reuse.EXPOSED
        elif finish_type == FormworkFinishType.HIDDEN:
            return self.reuse.FOUNDATION
        else:
            return self.reuse.STANDARD
    
    def _get_labor_unit_price(self, member_type: str) -> float:
        """部材種別から労務単価を取得"""
        labor_prices = {
            "column": self.unit_prices.LABOR_COLUMN,
            "beam": self.unit_prices.LABOR_BEAM,
            "wall": self.unit_prices.LABOR_WALL,
            "slab": self.unit_prices.LABOR_SLAB,
            "stair": self.unit_prices.LABOR_STAIR,
        }
        return labor_prices.get(member_type, 3000)


# シングルトン
_cost_service: Optional[FormworkCostService] = None


def get_formwork_cost_service() -> FormworkCostService:
    global _cost_service
    if _cost_service is None:
        _cost_service = FormworkCostService()
    return _cost_service
