"""
JIS Z 8401 準拠の端数処理

建設積算では ROUND_HALF_UP（四捨五入）が実務標準。
estimation_service が使っていた ROUND_HALF_EVEN（偶数丸め）は
JIS Z 8401 の定義と異なるため、ROUND_HALF_UP に統一した。
"""
from decimal import ROUND_HALF_UP, Decimal


def jis_round(value: float, digits: int = 2) -> float:
    """JIS Z 8401 準拠の四捨五入（ROUND_HALF_UP）。

    Args:
        value: 丸め対象の値
        digits: 小数点以下の桁数（デフォルト2）

    Returns:
        丸め後の float 値
    """
    if value is None:
        return 0.0
    # 2 進の誤差（1e-13 前後）で 22.995 が 22.99499… になり、ちょうど半分の値の結果が位置で割れるのを防ぐ。
    # 桁を減らしすぎると本物の微小な控除（1e-9 程度）まで消えるので 12 桁にとどめる
    d = Decimal(str(round(float(value), 12)))
    quantizer = Decimal(10) ** -digits
    return float(d.quantize(quantizer, rounding=ROUND_HALF_UP))
