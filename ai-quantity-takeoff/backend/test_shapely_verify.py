"""
簡易テスト検証スクリプト
"""

import sys
import os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from shapely.geometry import box
from shapely import equals, set_precision

def test_shapely_basic():
    """
    Shapely基本機能テスト
    """
    print("🔍 Shapely基本機能テスト開始...")
    
    # 1. ボックス作成
    poly1 = box(0, 0, 1.0, 1.0)
    print(f"✅ ボックス作成: 面積={poly1.area:.6f} m²")
    
    # 2. 精度テスト
    poly2 = box(0, 0, 1.0001, 1.0)
    poly2_snapped = set_precision(poly2, 0.001)
    
    # 面積で比較（Shapely 2.0互換）
    assert abs(poly1.area - poly2_snapped.area) < 0.001
    print(f"✅ 精度テスト成功: {poly1.area:.6f} ≈ {poly2_snapped.area:.6f}")
    
    # 3. ブール演算
    poly3 = box(0.5, 0, 1.5, 1.0)
    intersection = poly1.intersection(poly3)
    print(f"✅ ブール演算成功: 交差面積={intersection.area:.6f} m²")
    
    print("\n✅ 全てのテスト成功")
    return True

if __name__ == "__main__":
    try:
        success = test_shapely_basic()
        sys.exit(0 if success else 1)
    except Exception as e:
        print(f"\n❌ エラー: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
