"""
MLIT基準完全準拠の検証テストスクリプト

このスクリプトは以下を検証します:
1. 部材接続部閾値（1.0m²）が正しく動作すること
2. EPSILON比較が正しく動作すること
3. 既存の0.5m²閾値が正常に動作すること
"""

import sys
import os

# プロジェクトルートをPYTHONPATHに追加
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from app.core.constants import (
    EPSILON,
    OPENING_DEDUCTION_THRESHOLD,
    CONNECTION_DEDUCTION_THRESHOLD,
    PREMIUM_MATERIAL_THRESHOLD,
    GRID_TOLERANCE
)
from app.core.math_utils import (
    is_greater_than,
    is_less_than,
    is_greater_than_or_equal,
    is_less_than_or_equal,
    is_equal
)

def test_constants():
    """定数が正しく定義されているかテスト"""
    print("=" * 60)
    print("定数定義のテスト")
    print("=" * 60)
    
    assert EPSILON == 0.001, f"EPSILON should be 0.001, got {EPSILON}"
    print(f"✅ EPSILON = {EPSILON} m")
    
    assert OPENING_DEDUCTION_THRESHOLD == 0.5, f"OPENING_DEDUCTION_THRESHOLD should be 0.5, got {OPENING_DEDUCTION_THRESHOLD}"
    print(f"✅ OPENING_DEDUCTION_THRESHOLD = {OPENING_DEDUCTION_THRESHOLD} m²")
    
    assert CONNECTION_DEDUCTION_THRESHOLD == 1.0, f"CONNECTION_DEDUCTION_THRESHOLD should be 1.0, got {CONNECTION_DEDUCTION_THRESHOLD}"
    print(f"✅ CONNECTION_DEDUCTION_THRESHOLD = {CONNECTION_DEDUCTION_THRESHOLD} m²")
    
    assert PREMIUM_MATERIAL_THRESHOLD == 0.1, f"PREMIUM_MATERIAL_THRESHOLD should be 0.1, got {PREMIUM_MATERIAL_THRESHOLD}"
    print(f"✅ PREMIUM_MATERIAL_THRESHOLD = {PREMIUM_MATERIAL_THRESHOLD} m²")
    
    assert GRID_TOLERANCE == 0.001, f"GRID_TOLERANCE should be 0.001, got {GRID_TOLERANCE}"
    print(f"✅ GRID_TOLERANCE = {GRID_TOLERANCE} 単位")
    
    print()

def test_epsilon_comparison():
    """EPSILON比較関数のテスト"""
    print("=" * 60)
    print("EPSILON比較関数のテスト")
    print("=" * 60)
    
    # is_greater_than のテスト
    assert is_greater_than(0.5001, 0.5) == False, "0.5001 should NOT be > 0.5 (within EPSILON)"
    print("✅ is_greater_than(0.5001, 0.5) = False (誤差範囲内)")
    
    assert is_greater_than(0.502, 0.5) == True, "0.502 should be > 0.5"
    print("✅ is_greater_than(0.502, 0.5) = True")
    
    # is_less_than_or_equal のテスト
    assert is_less_than_or_equal(1.0000, 1.0) == True, "1.0000 should be <= 1.0"
    print("✅ is_less_than_or_equal(1.0000, 1.0) = True")
    
    assert is_less_than_or_equal(1.0001, 1.0) == True, "1.0001 should be <= 1.0 (within EPSILON)"
    print("✅ is_less_than_or_equal(1.0001, 1.0) = True (誤差範囲内)")
    
    assert is_less_than_or_equal(1.002, 1.0) == False, "1.002 should NOT be <= 1.0"
    print("✅ is_less_than_or_equal(1.002, 1.0) = False")
    
    # is_equal のテスト
    assert is_equal(0.5000, 0.5000) == True, "0.5000 should equal 0.5000"
    print("✅ is_equal(0.5000, 0.5000) = True")
    
    assert is_equal(0.5001, 0.5000) == True, "0.5001 should equal 0.5000 (within EPSILON)"
    print("✅ is_equal(0.5001, 0.5000) = True (誤差範囲内)")
    
    assert is_equal(0.5020, 0.5000) == False, "0.5020 should NOT equal 0.5000"
    print("✅ is_equal(0.5020, 0.5000) = False")
    
    print()

def test_connection_threshold():
    """部材接続部閾値（1.0m²）のテスト"""
    print("=" * 60)
    print("部材接続部閾値（1.0m²）のテスト")
    print("=" * 60)
    
    # 1.0m²以下の場合は控除しない
    area_1 = 0.9
    should_deduct_1 = is_greater_than(area_1, CONNECTION_DEDUCTION_THRESHOLD)
    assert should_deduct_1 == False, f"{area_1}m² should NOT be deducted"
    print(f"✅ {area_1}m² <= 1.0m² → 控除しない")
    
    area_2 = 1.0
    should_deduct_2 = is_greater_than(area_2, CONNECTION_DEDUCTION_THRESHOLD)
    assert should_deduct_2 == False, f"{area_2}m² should NOT be deducted (within EPSILON)"
    print(f"✅ {area_2}m² <= 1.0m² → 控除しない（誤差範囲内）")
    
    # 1.0m²超の場合は控除する
    area_3 = 1.1
    should_deduct_3 = is_greater_than(area_3, CONNECTION_DEDUCTION_THRESHOLD)
    assert should_deduct_3 == True, f"{area_3}m² should be deducted"
    print(f"✅ {area_3}m² > 1.0m² → 控除する")
    
    print()

def test_opening_threshold():
    """開口部控除閾値（0.5m²）のテスト"""
    print("=" * 60)
    print("開口部控除閾値（0.5m²）のテスト")
    print("=" * 60)
    
    # 0.5m²以下の場合は控除しない
    area_1 = 0.4
    should_deduct_1 = is_greater_than(area_1, OPENING_DEDUCTION_THRESHOLD)
    assert should_deduct_1 == False, f"{area_1}m² should NOT be deducted"
    print(f"✅ {area_1}m² <= 0.5m² → 控除しない")
    
    area_2 = 0.5
    should_deduct_2 = is_greater_than(area_2, OPENING_DEDUCTION_THRESHOLD)
    assert should_deduct_2 == False, f"{area_2}m² should NOT be deducted (within EPSILON)"
    print(f"✅ {area_2}m² <= 0.5m² → 控除しない（誤差範囲内）")
    
    # 0.5m²超の場合は控除する
    area_3 = 0.6
    should_deduct_3 = is_greater_than(area_3, OPENING_DEDUCTION_THRESHOLD)
    assert should_deduct_3 == True, f"{area_3}m² should be deducted"
    print(f"✅ {area_3}m² > 0.5m² → 控除する")
    
    print()

if __name__ == "__main__":
    try:
        test_constants()
        test_epsilon_comparison()
        test_connection_threshold()
        test_opening_threshold()
        
        print("=" * 60)
        print("✅ 全てのテストが成功しました！")
        print("=" * 60)
        print()
        print("MLIT基準完全準拠の実装が完了しました:")
        print(f"  - EPSILON定数: {EPSILON}m")
        print(f"  - 部材接続部閾値: {CONNECTION_DEDUCTION_THRESHOLD}m²")
        print(f"  - 開口部控除閾値: {OPENING_DEDUCTION_THRESHOLD}m²")
        print(f"  - 高価材料閾値: {PREMIUM_MATERIAL_THRESHOLD}m²")
        
    except AssertionError as e:
        print(f"❌ テスト失敗: {e}")
        sys.exit(1)
    except Exception as e:
        print(f"❌ エラー: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
