"""
型枠工事特有の計算ロジック

このモジュールは、単純な面積計算だけでなく、
「転用回数」「支保工の高さ」「工法」などの実務的な要素を考慮して
型枠工事の正確なコストを算出します。
"""

from typing import Literal, Dict, Optional
from pydantic import BaseModel

from app.schemas import FormworkCostBreakdown

class FormworkCalculator:
    """型枠計算エンジン"""
    
    # 支保工タイプ別の基準高さ（m）
    SUPPORT_HEIGHT_THRESHOLDS = {
        "pipe": 3.5,      # パイプサポート: 3.5m以下
        "frame": 6.0,     # 枠組足場: 6.0m以下
        "system": 999.0   # システム支保工: 6.0m超
    }
    
    # 支保工タイプ別の追加単価（円/㎡）
    # ※ 実勢価格に基づく概算値
    SUPPORT_COST_PREMIUM = {
        "pipe": 0,       # 標準（追加なし）
        "frame": 1500,   # 枠組足場設置手間 + 損料
        "system": 3500   # システム支保工（OKサポート等）
    }
    
    def calculate_formwork_cost(
        self,
        area_sqm: float,
        ceiling_height_m: float,
        reuse_count: int = 3,
        formwork_type: Literal["wall", "slab", "beam", "column", "stairs"] = "wall",
        finish_type: Literal["standard", "exposed", "coated"] = "standard"
    ) -> FormworkCostBreakdown:
        """
        型枠コストを計算
        
        Args:
            area_sqm: 型枠面積（㎡）
            ceiling_height_m: 階高（m）
            reuse_count: 転用回数（デフォルト3回）
            formwork_type: 型枠種類
            finish_type: 仕上げ区分 (standard=普通, exposed=打放し, coated=塗装)
        
        Returns:
            FormworkCostBreakdown: 詳細なコスト内訳
        """
        # Safety Checks
        if area_sqm < 0:
            print(f"⚠️ Warning: Negative area {area_sqm}. Using absolute value.")
            area_sqm = abs(area_sqm)

        if ceiling_height_m <= 0:
             print(f"⚠️ Warning: Invalid ceiling_height {ceiling_height_m}. Using default 2.5m.")
             ceiling_height_m = 2.5

        # 1. 仕上げ区分に基づく転用回数・単価補正
        adjusted_reuse_count = reuse_count
        finish_premium_ratio = 0.0
        
        if finish_type == "exposed":
            # 打放し：転用は原則不可（または非常に少ない）
            adjusted_reuse_count = 1
            finish_premium_ratio = 0.2  # 材の選定・加工手間増 (+20%)
        elif finish_type == "coated":
            # 塗装合板：転用回数が多い
            adjusted_reuse_count = max(reuse_count, 10) # 最低でも10回は使えると仮定
            finish_premium_ratio = 0.1  # 材料自体が高い (+10%)
        
        if adjusted_reuse_count < 1: adjusted_reuse_count = 1

        # 2. 基本単価の取得
        base_unit_material = self._get_base_material_cost(formwork_type)
        
        # 仕上げ割増を適用
        base_unit_material = base_unit_material * (1.0 + finish_premium_ratio)
        
        # 3. 支保工タイプの自動選定
        support_type = self._determine_support_type(ceiling_height_m)
        
        # 4. 支保工による追加コスト
        support_premium = 0.0
        if formwork_type in ["slab", "beam"]:
            support_premium = self.SUPPORT_COST_PREMIUM.get(support_type, 0)
        
        # 5. 転用回数による減価償却計算
        depreciation_cost = base_unit_material / adjusted_reuse_count
        
        # 6. 労務費の計算
        labor_cost = self._calculate_labor_cost(formwork_type, support_type)
        
        # 7. 最終単価
        final_unit_cost = depreciation_cost + support_premium + labor_cost
        
        # 8. 総額計算
        total_cost = area_sqm * final_unit_cost
        
        return FormworkCostBreakdown(
            area_sqm=area_sqm,
            ceiling_height_m=ceiling_height_m,
            support_type=support_type if formwork_type in ["slab", "beam"] else "none",
            reuse_count=adjusted_reuse_count,
            finish_type=finish_type,
            base_unit_cost=base_unit_material,
            depreciation_cost=depreciation_cost,
            support_premium=support_premium,
            final_unit_cost=final_unit_cost,
            total_cost=total_cost,
            cost_details={
                "材料費（償却後）": depreciation_cost * area_sqm,
                "支保工費": support_premium * area_sqm,
                "労務費": labor_cost * area_sqm
            }
        )
    
    def _determine_support_type(self, height_m: float) -> str:
        """階高に基づき支保工タイプを自動選定"""
        if height_m <= self.SUPPORT_HEIGHT_THRESHOLDS["pipe"]:
            return "pipe"
        elif height_m <= self.SUPPORT_HEIGHT_THRESHOLDS["frame"]:
            return "frame"
        else:
            return "system"
    
    def _get_base_material_cost(self, formwork_type: str) -> float:
        """型枠種類別の基本材料費（転用前）"""
        cost_map = {
            "wall": 2500,    # 壁
            "slab": 2500,    # スラブ
            "beam": 3000,    # 梁
            "column": 2800,  # 柱
            "stairs": 4500   # 階段
        }
        return cost_map.get(formwork_type, 2500)
    
    def _calculate_labor_cost(self, formwork_type: str, support_type: str) -> float:
        """労務費を計算"""
        base_labor_hours = {
            "wall": 0.5,
            "slab": 0.4,
            "beam": 0.7,
            "column": 0.6,
            "stairs": 1.8
        }
        
        hours = base_labor_hours.get(formwork_type, 0.5)
        
        if support_type == "frame":
            hours *= 1.2
        elif support_type == "system":
            hours *= 1.5
            
        hourly_rate = 3500
        return hours * hourly_rate

