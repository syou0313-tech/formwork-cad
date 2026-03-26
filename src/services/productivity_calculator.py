"""
補正計算エンジン

条件に応じた歩掛の自動補正を行う
"""
from decimal import Decimal
from typing import Dict, Any, Optional
import logging

logger = logging.getLogger(__name__)


class ProductivityCalculator:
    """歩掛補正計算エンジン"""
    
    def __init__(self):
        """初期化"""
        self.logger = logger
    
    def calculate_adjusted_productivity(
        self,
        base_productivity: Decimal,
        conditions: Optional[Dict[str, Any]] = None
    ) -> Decimal:
        """
        補正係数を適用した歩掛を計算
        
        Args:
            base_productivity: 基準歩掛 (人工/m²)
            conditions: 作業条件 {
                'is_high_place': bool,      # 高所作業
                'height_meters': float,     # 高さ (m)
                'is_narrow_space': bool,    # 狭小空間
                'is_winter': bool,          # 冬季 (11月-3月)
                'custom_factor': float      # カスタム補正係数
            }
        
        Returns:
            補正後の歩掛 (人工/m²)
        
        Examples:
            >>> calc = ProductivityCalculator()
            >>> calc.calculate_adjusted_productivity(
            ...     Decimal('0.20'),
            ...     {'is_high_place': True, 'height_meters': 8}
            ... )
            Decimal('0.26')  # 0.20 × 1.3 (高所補正)
        """
        if conditions is None:
            conditions = {}
        
        # 基準歩掛の検証
        if base_productivity <= 0:
            raise ValueError(f"base_productivity must be positive, got {base_productivity}")
        
        factor = Decimal('1.0')
        applied_factors = []
        
        # 高所補正
        if conditions.get('is_high_place', False):
            height_factor = self._calculate_height_factor(
                conditions.get('height_meters', 0)
            )
            factor *= height_factor
            applied_factors.append(f"高所補正({height_factor})")
        
        # 狭小空間補正
        if conditions.get('is_narrow_space', False):
            narrow_factor = Decimal('1.3')
            factor *= narrow_factor
            applied_factors.append(f"狭小補正({narrow_factor})")
        
        # 冬季補正
        if conditions.get('is_winter', False):
            winter_factor = Decimal('1.1')
            factor *= winter_factor
            applied_factors.append(f"冬季補正({winter_factor})")
        
        # カスタム補正係数
        if 'custom_factor' in conditions:
            custom = Decimal(str(conditions['custom_factor']))
            if custom <= 0:
                raise ValueError(f"custom_factor must be positive, got {custom}")
            factor *= custom
            applied_factors.append(f"カスタム補正({custom})")
        
        # 補正後の歩掛
        adjusted = base_productivity * factor
        
        # ログ出力
        if applied_factors:
            self.logger.info(
                f"歩掛補正: {base_productivity} → {adjusted} "
                f"(適用: {', '.join(applied_factors)})"
            )
        
        return adjusted.quantize(Decimal('0.0001'))
    
    def _calculate_height_factor(self, height_meters: float) -> Decimal:
        """
        高さに応じた補正係数を計算
        
        Args:
            height_meters: 作業高さ (m)
        
        Returns:
            補正係数
        
        補正基準:
            - 10m超: 1.5倍
            - 5m超10m以下: 1.3倍
            - 2m超5m以下: 1.2倍
            - 2m以下: 1.0倍 (補正なし)
        """
        if height_meters > 10:
            return Decimal('1.5')
        elif height_meters > 5:
            return Decimal('1.3')
        elif height_meters > 2:
            return Decimal('1.2')
        else:
            return Decimal('1.0')
    
    def validate_productivity_range(
        self,
        productivity: Decimal,
        min_value: Optional[Decimal] = None,
        max_value: Optional[Decimal] = None
    ) -> bool:
        """
        歩掛が妥当な範囲内かチェック
        
        Args:
            productivity: チェック対象の歩掛
            min_value: 最小値 (Noneの場合はチェックしない)
            max_value: 最大値 (Noneの場合はチェックしない)
        
        Returns:
            True: 範囲内
            False: 範囲外
        
        Raises:
            ValueError: min_value > max_value の場合
        """
        if min_value is not None and max_value is not None:
            if min_value > max_value:
                raise ValueError(
                    f"min_value ({min_value}) must be <= max_value ({max_value})"
                )
        
        if min_value is not None and productivity < min_value:
            self.logger.warning(
                f"歩掛が最小値を下回っています: {productivity} < {min_value}"
            )
            return False
        
        if max_value is not None and productivity > max_value:
            self.logger.warning(
                f"歩掛が最大値を上回っています: {productivity} > {max_value}"
            )
            return False
        
        return True
    
    def calculate_man_days(
        self,
        area: Decimal,
        productivity: Decimal
    ) -> Decimal:
        """
        人工数を計算
        
        Args:
            area: 面積 (m²)
            productivity: 歩掛 (人工/m²)
        
        Returns:
            人工数
        
        Examples:
            >>> calc = ProductivityCalculator()
            >>> calc.calculate_man_days(Decimal('100'), Decimal('0.25'))
            Decimal('25.00')
        """
        if area < 0:
            raise ValueError(f"area must be non-negative, got {area}")
        if productivity <= 0:
            raise ValueError(f"productivity must be positive, got {productivity}")
        
        man_days = area * productivity
        return man_days.quantize(Decimal('0.01'))
