"""
計算結果比較エンジン

2種類の計算方法（PostGIS vs Manifold-3d）の結果を比較し、差分を検出します。
"""

from typing import Dict, Any, Optional
from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class CalculationResult:
    """計算結果"""
    method: str  # "postgis" or "manifold3d"
    total_formwork_sqm: float
    columns_sqm: float = 0.0
    beams_sqm: float = 0.0
    walls_sqm: float = 0.0
    slabs_sqm: float = 0.0
    execution_time_ms: float = 0.0
    calculated_at: datetime = field(default_factory=datetime.now)
    
    def to_dict(self) -> Dict[str, Any]:
        """辞書形式に変換"""
        return {
            "method": self.method,
            "total_formwork_sqm": self.total_formwork_sqm,
            "columns_sqm": self.columns_sqm,
            "beams_sqm": self.beams_sqm,
            "walls_sqm": self.walls_sqm,
            "slabs_sqm": self.slabs_sqm,
            "execution_time_ms": self.execution_time_ms,
            "calculated_at": self.calculated_at.isoformat()
        }


@dataclass
class DifferenceDetail:
    """差分詳細"""
    value_a: float
    value_b: float
    diff: float
    percent: float
    is_significant: bool
    
    def to_dict(self) -> Dict[str, Any]:
        """辞書形式に変換"""
        return {
            "value_a": self.value_a,
            "value_b": self.value_b,
            "diff": self.diff,
            "percent": self.percent,
            "is_significant": self.is_significant
        }


class CalculationComparator:
    """計算結果比較エンジン
    
    2つの計算結果を比較し、差分が許容誤差を超えているかを判定します。
    """
    
    def __init__(self, tolerance_percent: float = 1.0):
        """
        Args:
            tolerance_percent: 許容誤差（パーセント）
        """
        self.tolerance_percent = tolerance_percent
    
    def compare(
        self,
        result_a: CalculationResult,
        result_b: CalculationResult
    ) -> Dict[str, Any]:
        """2つの計算結果を比較
        
        Args:
            result_a: 計算結果A（通常はPostGIS）
            result_b: 計算結果B（通常はManifold-3d）
            
        Returns:
            比較結果
        """
        differences = {
            "total": self._calculate_diff(
                result_a.total_formwork_sqm,
                result_b.total_formwork_sqm
            ),
            "columns": self._calculate_diff(
                result_a.columns_sqm,
                result_b.columns_sqm
            ),
            "beams": self._calculate_diff(
                result_a.beams_sqm,
                result_b.beams_sqm
            ),
            "walls": self._calculate_diff(
                result_a.walls_sqm,
                result_b.walls_sqm
            ),
            "slabs": self._calculate_diff(
                result_a.slabs_sqm,
                result_b.slabs_sqm
            )
        }
        
        # 許容誤差を超えているか判定
        has_significant_diff = any(
            diff.is_significant
            for diff in differences.values()
        )
        
        # 最大差分を特定
        max_diff_key = max(
            differences.keys(),
            key=lambda k: abs(differences[k].percent)
        )
        max_diff = differences[max_diff_key]
        
        return {
            "result_a": result_a.to_dict(),
            "result_b": result_b.to_dict(),
            "differences": {
                k: v.to_dict() for k, v in differences.items()
            },
            "has_significant_diff": has_significant_diff,
            "tolerance_percent": self.tolerance_percent,
            "max_diff_category": max_diff_key,
            "max_diff_percent": max_diff.percent,
            "recommendation": self._generate_recommendation(
                differences,
                has_significant_diff
            ),
            "alert_level": self._determine_alert_level(max_diff.percent)
        }
    
    def _calculate_diff(
        self,
        value_a: float,
        value_b: float
    ) -> DifferenceDetail:
        """差分を計算
        
        Args:
            value_a: 値A
            value_b: 値B
            
        Returns:
            差分詳細
        """
        diff = value_a - value_b
        
        # ゼロ除算を防ぐ
        if value_a == 0:
            percent = 0.0 if value_b == 0 else 100.0
        else:
            percent = (diff / value_a * 100)
        
        is_significant = abs(percent) > self.tolerance_percent
        
        return DifferenceDetail(
            value_a=value_a,
            value_b=value_b,
            diff=diff,
            percent=percent,
            is_significant=is_significant
        )
    
    def _generate_recommendation(
        self,
        differences: Dict[str, DifferenceDetail],
        has_significant_diff: bool
    ) -> str:
        """修正推奨を生成
        
        Args:
            differences: 差分詳細の辞書
            has_significant_diff: 有意な差分があるか
            
        Returns:
            推奨メッセージ
        """
        if not has_significant_diff:
            return "差分は許容範囲内です。計算結果は信頼できます。"
        
        # 最大差分を特定
        max_diff_key = max(
            differences.keys(),
            key=lambda k: abs(differences[k].percent)
        )
        max_diff = differences[max_diff_key]
        
        category_names = {
            "total": "合計",
            "columns": "柱",
            "beams": "梁",
            "walls": "壁",
            "slabs": "スラブ"
        }
        
        category_name = category_names.get(max_diff_key, max_diff_key)
        
        recommendations = [
            f"{category_name}の差分が{abs(max_diff.percent):.2f}%と大きいため、以下を確認してください：",
            f"1. {category_name}の寸法が正しく入力されているか",
            f"2. {category_name}の配置が正しいか",
            "3. 重複している部材がないか",
            "4. 控除（減算）が正しく適用されているか"
        ]
        
        return "\n".join(recommendations)
    
    def _determine_alert_level(self, max_diff_percent: float) -> str:
        """アラートレベルを判定
        
        Args:
            max_diff_percent: 最大差分（パーセント）
            
        Returns:
            アラートレベル（"info", "warning", "error"）
        """
        abs_diff = abs(max_diff_percent)
        
        if abs_diff <= self.tolerance_percent:
            return "info"
        elif abs_diff <= self.tolerance_percent * 3:
            return "warning"
        else:
            return "error"
