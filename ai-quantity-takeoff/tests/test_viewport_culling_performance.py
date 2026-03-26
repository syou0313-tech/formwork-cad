"""
ビューポート・カリング パフォーマンステスト
大規模データセットでのパフォーマンスを測定
"""

import time
import requests
from typing import Dict, List

# テスト設定
API_BASE = "http://localhost:8085"
PROJECT_ID = "e2426f9f-b895-4442-8883-0b5843729202"  # テストプロジェクトID

def test_viewport_culling_performance():
    """ビューポート・カリングのパフォーマンステスト"""
    
    print("=" * 60)
    print("ビューポート・カリング パフォーマンステスト")
    print("=" * 60)
    
    # 1. bbox なしでの全データ取得
    print("\n[Test 1] 全データ取得 (bbox=none)")
    start_time = time.time()
    
    columns_all = requests.get(f"{API_BASE}/api/spatial/columns/{PROJECT_ID}").json()
    beams_all = requests.get(f"{API_BASE}/api/spatial/beams/{PROJECT_ID}").json()
    walls_all = requests.get(f"{API_BASE}/api/spatial/walls/{PROJECT_ID}").json()
    slabs_all = requests.get(f"{API_BASE}/api/spatial/slabs/{PROJECT_ID}").json()
    
    total_all = len(columns_all) + len(beams_all) + len(walls_all) + len(slabs_all)
    duration_all = (time.time() - start_time) * 1000  # ms
    
    print(f"  柱: {len(columns_all)}")
    print(f"  梁: {len(beams_all)}")
    print(f"  壁: {len(walls_all)}")
    print(f"  スラブ: {len(slabs_all)}")
    print(f"  合計: {total_all} オブジェクト")
    print(f"  応答時間: {duration_all:.0f}ms")
    
    # 2. bbox ありでの部分データ取得（小さいビューポート）
    print("\n[Test 2] 部分データ取得 (bbox=small)")
    bbox_small = "-100,-100,100,100"  # 小さいビューポート
    start_time = time.time()
    
    columns_small = requests.get(
        f"{API_BASE}/api/spatial/columns/{PROJECT_ID}?bbox={bbox_small}"
    ).json()
    beams_small = requests.get(
        f"{API_BASE}/api/spatial/beams/{PROJECT_ID}?bbox={bbox_small}"
    ).json()
    walls_small = requests.get(
        f"{API_BASE}/api/spatial/walls/{PROJECT_ID}?bbox={bbox_small}"
    ).json()
    slabs_small = requests.get(
        f"{API_BASE}/api/spatial/slabs/{PROJECT_ID}?bbox={bbox_small}"
    ).json()
    
    total_small = len(columns_small) + len(beams_small) + len(walls_small) + len(slabs_small)
    duration_small = (time.time() - start_time) * 1000  # ms
    
    print(f"  柱: {len(columns_small)}")
    print(f"  梁: {len(beams_small)}")
    print(f"  壁: {len(walls_small)}")
    print(f"  スラブ: {len(slabs_small)}")
    print(f"  合計: {total_small} オブジェクト")
    print(f"  応答時間: {duration_small:.0f}ms")
    
    # 3. bbox ありでの部分データ取得（中程度のビューポート）
    print("\n[Test 3] 部分データ取得 (bbox=medium)")
    bbox_medium = "-500,-500,500,500"  # 中程度のビューポート
    start_time = time.time()
    
    columns_medium = requests.get(
        f"{API_BASE}/api/spatial/columns/{PROJECT_ID}?bbox={bbox_medium}"
    ).json()
    beams_medium = requests.get(
        f"{API_BASE}/api/spatial/beams/{PROJECT_ID}?bbox={bbox_medium}"
    ).json()
    walls_medium = requests.get(
        f"{API_BASE}/api/spatial/walls/{PROJECT_ID}?bbox={bbox_medium}"
    ).json()
    slabs_medium = requests.get(
        f"{API_BASE}/api/spatial/slabs/{PROJECT_ID}?bbox={bbox_medium}"
    ).json()
    
    total_medium = len(columns_medium) + len(beams_medium) + len(walls_medium) + len(slabs_medium)
    duration_medium = (time.time() - start_time) * 1000  # ms
    
    print(f"  柱: {len(columns_medium)}")
    print(f"  梁: {len(beams_medium)}")
    print(f"  壁: {len(walls_medium)}")
    print(f"  スラブ: {len(slabs_medium)}")
    print(f"  合計: {total_medium} オブジェクト")
    print(f"  応答時間: {duration_medium:.0f}ms")
    
    # 4. パフォーマンスサマリー
    print("\n" + "=" * 60)
    print("パフォーマンスサマリー")
    print("=" * 60)
    
    if total_all > 0:
        reduction_small = (1 - total_small / total_all) * 100
        reduction_medium = (1 - total_medium / total_all) * 100
        speedup_small = duration_all / duration_small if duration_small > 0 else 0
        speedup_medium = duration_all / duration_medium if duration_medium > 0 else 0
        
        print(f"\n[Small Viewport]")
        print(f"  データ削減率: {reduction_small:.1f}% ({total_small}/{total_all})")
        print(f"  応答時間短縮: {duration_all:.0f}ms → {duration_small:.0f}ms ({speedup_small:.1f}x)")
        
        print(f"\n[Medium Viewport]")
        print(f"  データ削減率: {reduction_medium:.1f}% ({total_medium}/{total_all})")
        print(f"  応答時間短縮: {duration_all:.0f}ms → {duration_medium:.0f}ms ({speedup_medium:.1f}x)")
        
        print(f"\n[結論]")
        if reduction_small > 50:
            print(f"  ✅ ビューポート・カリングは効果的です！")
            print(f"  ✅ 小さいビューポートで{reduction_small:.1f}%のデータ削減を達成")
            print(f"  ✅ 応答時間が{speedup_small:.1f}倍高速化")
        else:
            print(f"  ⚠️ データ削減率が低い可能性があります")
            print(f"  ⚠️ より多くのテストデータが必要かもしれません")
    else:
        print("  ❌ テストデータが存在しません")
        print("  ❌ create_large_test_data.py を実行してください")
    
    print("\n" + "=" * 60)

if __name__ == "__main__":
    try:
        test_viewport_culling_performance()
    except requests.exceptions.ConnectionError:
        print("❌ APIサーバーに接続できません")
        print("docker-compose up でサーバーを起動してください")
    except Exception as e:
        print(f"❌ エラーが発生しました: {e}")
        import traceback
        traceback.print_exc()
