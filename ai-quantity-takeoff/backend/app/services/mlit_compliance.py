"""
MLIT (国土交通省) 公共建築工事数量積算基準 適用エンジン

このモジュールは、AIが計算した幾何学的な面積に対し、
MLIT基準に基づく「制度的な正解」を適用します。

主な機能:
- 開口部控除ルール（0.5㎡基準、0.1㎡基準）
- ハンチの取り扱い
- 端数処理
"""

from typing import List, Tuple
from app.schemas import (
    FeatureDefinition, 
    Point2D, 
    MLITComplianceSettings,
    DeductionDetail,
    MLITComplianceResult
)
import math
from app.core.constants import (
    OPENING_DEDUCTION_THRESHOLD,
    PREMIUM_MATERIAL_THRESHOLD
)
from app.core.math_utils import is_less_than_or_equal, is_greater_than


class MLITComplianceEngine:
    """MLIT基準適用エンジン"""
    
    def __init__(self, settings: MLITComplianceSettings):
        """
        Args:
            settings: MLIT基準設定
        """
        self.settings = settings
        self.applied_rules = []
    
    def apply_compliance(
        self, 
        wall_area: float, 
        openings: List[FeatureDefinition]
    ) -> MLITComplianceResult:
        """
        MLIT基準を適用
        
        Args:
            wall_area: 壁の幾何学的面積（㎡）
            openings: 開口部リスト
        
        Returns:
            MLIT基準適用結果
        """
        if not self.settings.enabled:
            # MLIT基準が無効の場合は、幾何学的面積をそのまま返す
            return MLITComplianceResult(
                enabled=False,
                geometric_area=wall_area,
                mlit_compliant_area=wall_area,
                deduction_details=[],
                applied_rules=[],
                settings=self.settings
            )
        
        # 開口部控除ルールを適用
        compliant_area, deduction_details = self._apply_opening_deduction_rules(
            wall_area, 
            openings
        )
        
        # 端数処理
        compliant_area = self._apply_rounding(compliant_area)
        self.applied_rules.append(f"端数処理: {self.settings.rounding_rule}")
        
        return MLITComplianceResult(
            enabled=True,
            geometric_area=wall_area,
            mlit_compliant_area=compliant_area,
            deduction_details=deduction_details,
            applied_rules=self.applied_rules,
            settings=self.settings
        )
    
    def _apply_opening_deduction_rules(
        self, 
        wall_area: float, 
        openings: List[FeatureDefinition]
    ) -> Tuple[float, List[DeductionDetail]]:
        """
        開口部控除ルールを適用
        
        MLIT基準:
        - 0.1㎡以下: 控除しない（無視）
        - 0.1㎡超〜0.5㎡以下: 控除しない（ただし記録）
        - 0.5㎡超: 全額控除
        
        Returns:
            (控除後面積, 控除詳細リスト)
        """
        deduction_details = []
        total_deduction = 0.0
        
        for opening in openings:
            area = self._calculate_polygon_area(opening.polygon_vertices)
            
            if is_less_than_or_equal(area, self.settings.small_opening_threshold_sqm):
                # 0.1m²以下: 完全無視
                deduction_details.append(DeductionDetail(
                    element_id=opening.id,
                    element_name=opening.name,
                    geometric_area=area,
                    deducted_area=0.0,
                    reason=f"{self.settings.small_opening_threshold_sqm}㎡以下のため控除なし（MLIT基準）",
                    mlit_rule_applied="小開口部無視ルール"
                ))
                self.applied_rules.append(f"小開口部無視: {opening.name} ({area:.3f}㎡)")
            
            elif is_less_than_or_equal(area, self.settings.opening_threshold_sqm):
                # 0.1m²超〜0.5m²以下: 控除しない（記録のみ）
                deduction_details.append(DeductionDetail(
                    element_id=opening.id,
                    element_name=opening.name,
                    geometric_area=area,
                    deducted_area=0.0,
                    reason=f"{self.settings.opening_threshold_sqm}㎡以下のため控除なし（MLIT基準）",
                    mlit_rule_applied="開口部控除閾値ルール"
                ))
                self.applied_rules.append(f"開口部控除なし: {opening.name} ({area:.3f}㎡)")
            
            else:
                # 0.5㎡超: 全額控除
                total_deduction += area
                deduction_details.append(DeductionDetail(
                    element_id=opening.id,
                    element_name=opening.name,
                    geometric_area=area,
                    deducted_area=area,
                    reason=f"{self.settings.opening_threshold_sqm}㎡超のため全額控除",
                    mlit_rule_applied="開口部全額控除ルール"
                ))
                self.applied_rules.append(f"開口部控除: {opening.name} ({area:.3f}㎡)")
        
        compliant_area = wall_area - total_deduction
        
        return compliant_area, deduction_details
    
    def _calculate_polygon_area(self, vertices: List[Point2D]) -> float:
        """
        Shoelace公式でポリゴン面積を計算
        
        Args:
            vertices: 頂点リスト
        
        Returns:
            面積（㎡）
        """
        n = len(vertices)
        if n < 3:
            return 0.0
        
        area = 0.0
        for i in range(n):
            j = (i + 1) % n
            area += vertices[i].x * vertices[j].y
            area -= vertices[j].x * vertices[i].y
        
        return abs(area) / 2.0
    
    def _apply_rounding(self, value: float) -> float:
        """
        端数処理を適用
        
        Args:
            value: 処理前の値
        
        Returns:
            処理後の値
        """
        precision = self.settings.rounding_precision
        
        if self.settings.rounding_rule == "up":
            # 切り上げ
            multiplier = 10 ** precision
            return math.ceil(value * multiplier) / multiplier
        
        elif self.settings.rounding_rule == "down":
            # 切り捨て
            multiplier = 10 ** precision
            return math.floor(value * multiplier) / multiplier
        
        else:  # "nearest"
            # 四捨五入
            return round(value, precision)
    
    def calculate_haunch_area(
        self, 
        beam_width: float, 
        column_width: float
    ) -> float:
        """
        ハンチ（梁と柱の接合部）の型枠面積を計算
        
        MLIT基準: ハンチは梁の型枠に含める
        
        Args:
            beam_width: 梁幅（mm）
            column_width: 柱幅（mm）
        
        Returns:
            ハンチ面積（㎡）
        """
        if self.settings.haunch_calculation_method == "exclude":
            return 0.0
        
        # ハンチの三角形面積を計算
        # 簡易的には梁幅と柱幅の差の半分
        haunch_area = abs(beam_width - column_width) / 2
        
        if self.settings.haunch_calculation_method == "half":
            haunch_area = haunch_area / 2
        
        # mm² → ㎡ に変換
        haunch_area_sqm = haunch_area / 1_000_000
        
        self.applied_rules.append(
            f"ハンチ計算: {self.settings.haunch_calculation_method} ({haunch_area_sqm:.4f}㎡)"
        )
        
        return haunch_area_sqm
