"""
補正計算エンジンの動作確認スクリプト
"""
import sys
sys.path.append('/app')

from decimal import Decimal
from src.services.productivity_calculator import ProductivityCalculator

print("=" * 60)
print("補正計算エンジン 動作確認")
print("=" * 60)

calc = ProductivityCalculator()

# テスト1: 条件なし
print("\n[テスト1] 条件なし")
result = calc.calculate_adjusted_productivity(Decimal('0.20'), {})
print(f"  基準歩掛: 0.20")
print(f"  補正後: {result}")
print(f"  期待値: 0.2000")
print(f"  結果: {'✓ PASS' if result == Decimal('0.2000') else '✗ FAIL'}")

# テスト2: 高所作業(10m超)
print("\n[テスト2] 高所作業(10m超)")
result = calc.calculate_adjusted_productivity(
    Decimal('0.20'),
    {'is_high_place': True, 'height_meters': 12}
)
print(f"  基準歩掛: 0.20")
print(f"  条件: 高所12m")
print(f"  補正後: {result}")
print(f"  期待値: 0.3000 (1.5倍)")
print(f"  結果: {'✓ PASS' if result == Decimal('0.3000') else '✗ FAIL'}")

# テスト3: 複数条件
print("\n[テスト3] 複数条件")
result = calc.calculate_adjusted_productivity(
    Decimal('0.20'),
    {
        'is_high_place': True,
        'height_meters': 8,
        'is_narrow_space': True,
        'is_winter': True
    }
)
print(f"  基準歩掛: 0.20")
print(f"  条件: 高所8m + 狭小 + 冬季")
print(f"  補正後: {result}")
print(f"  期待値: 0.3718 (1.3 × 1.3 × 1.1)")
print(f"  結果: {'✓ PASS' if result == Decimal('0.3718') else '✗ FAIL'}")

# テスト4: 人工数計算
print("\n[テスト4] 人工数計算")
result = calc.calculate_man_days(Decimal('100'), Decimal('0.25'))
print(f"  面積: 100m²")
print(f"  歩掛: 0.25人工/m²")
print(f"  人工数: {result}")
print(f"  期待値: 25.00")
print(f"  結果: {'✓ PASS' if result == Decimal('25.00') else '✗ FAIL'}")

# テスト5: 範囲チェック
print("\n[テスト5] 範囲チェック")
result = calc.validate_productivity_range(
    Decimal('0.25'),
    min_value=Decimal('0.10'),
    max_value=Decimal('0.50')
)
print(f"  歩掛: 0.25")
print(f"  範囲: 0.10 - 0.50")
print(f"  結果: {result}")
print(f"  期待値: True")
print(f"  結果: {'✓ PASS' if result is True else '✗ FAIL'}")

# テスト6: エラーハンドリング
print("\n[テスト6] エラーハンドリング")
try:
    calc.calculate_adjusted_productivity(Decimal('-0.20'), {})
    print("  ✗ FAIL: 例外が発生しませんでした")
except ValueError as e:
    print(f"  ✓ PASS: 正しく例外が発生しました")
    print(f"  エラーメッセージ: {e}")

print("\n" + "=" * 60)
print("動作確認完了")
print("=" * 60)
