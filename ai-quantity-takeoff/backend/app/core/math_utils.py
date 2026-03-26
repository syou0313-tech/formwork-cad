"""
浮動小数点精度を考慮した数学ユーティリティ

このモジュールは、建築実務で許容される誤差範囲（EPSILON）を考慮した
浮動小数点比較関数を提供します。
"""

from app.core.constants import EPSILON


def is_greater_than(value: float, threshold: float) -> bool:
    """
    浮動小数点の精度を考慮した比較 (value > threshold)
    
    Args:
        value: 比較する値
        threshold: 閾値
    
    Returns:
        value > threshold + EPSILON の場合 True
    
    Example:
        >>> is_greater_than(0.5001, 0.5)  # True
        >>> is_greater_than(0.5000, 0.5)  # False (誤差範囲内)
    """
    return value > (threshold + EPSILON)


def is_less_than(value: float, threshold: float) -> bool:
    """
    浮動小数点の精度を考慮した比較 (value < threshold)
    
    Args:
        value: 比較する値
        threshold: 閾値
    
    Returns:
        value < threshold - EPSILON の場合 True
    """
    return value < (threshold - EPSILON)


def is_greater_than_or_equal(value: float, threshold: float) -> bool:
    """
    浮動小数点の精度を考慮した比較 (value >= threshold)
    
    Args:
        value: 比較する値
        threshold: 閾値
    
    Returns:
        value >= threshold - EPSILON の場合 True
    
    Example:
        >>> is_greater_than_or_equal(0.5000, 0.5)  # True
        >>> is_greater_than_or_equal(0.4999, 0.5)  # False
    """
    return value >= (threshold - EPSILON)


def is_less_than_or_equal(value: float, threshold: float) -> bool:
    """
    浮動小数点の精度を考慮した比較 (value <= threshold)
    
    Args:
        value: 比較する値
        threshold: 閾値
    
    Returns:
        value <= threshold + EPSILON の場合 True
    
    Example:
        >>> is_less_than_or_equal(1.0000, 1.0)  # True
        >>> is_less_than_or_equal(1.0001, 1.0)  # True (誤差範囲内)
        >>> is_less_than_or_equal(1.0020, 1.0)  # False
    """
    return value <= (threshold + EPSILON)


def is_equal(value1: float, value2: float) -> bool:
    """
    浮動小数点の精度を考慮した等価比較
    
    Args:
        value1: 比較する値1
        value2: 比較する値2
    
    Returns:
        |value1 - value2| <= EPSILON の場合 True
    
    Example:
        >>> is_equal(0.5000, 0.5000)  # True
        >>> is_equal(0.5001, 0.5000)  # True (誤差範囲内)
        >>> is_equal(0.5020, 0.5000)  # False
    """
    return abs(value1 - value2) <= EPSILON


def safe_round(value: float, decimals: int = 3) -> float:
    """
    安全な四捨五入（EPSILON を考慮）
    
    Args:
        value: 丸める値
        decimals: 小数点以下の桁数
    
    Returns:
        丸められた値
    """
    return round(value, decimals)
