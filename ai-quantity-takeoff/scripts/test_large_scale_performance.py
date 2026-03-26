"""
大規模データセット生成スクリプト
マンション規模（100〜900部材）のテストデータを生成
"""
import requests
import time
import uuid
from typing import List, Dict

API_BASE = "http://localhost:8085/api"


def generate_grid_columns(
    project_id: str,
    rows: int,
    cols: int,
    spacing: float = 5.0
) -> List[Dict]:
    """
    グリッド状に配置された柱を生成
    
    Args:
        project_id: プロジェクトID
        rows: 行数
        cols: 列数
        spacing: 柱間隔（メートル）
    
    Returns:
        作成された柱のリスト
    """
    columns = []
    total = rows * cols
    
    print(f"Creating {total} columns in {rows}x{cols} grid...")
    
    for i in range(rows):
        for j in range(cols):
            x = j * spacing
            y = i * spacing
            
            column_data = {
                "project_id": project_id,
                "geometry": f"POLYGON(({x} {y}, {x+0.5} {y}, {x+0.5} {y+0.5}, {x} {y+0.5}, {x} {y}))",
                "width_mm": 500,
                "depth_mm": 500,
                "height_mm": 3000,
                "column_type_name": f"C{i}-{j}"
            }
            
            response = requests.post(
                f"{API_BASE}/spatial/columns",
                json=column_data,
                timeout=10
            )
            
            if response.status_code == 200:
                columns.append(response.json())
                if (len(columns) % 10 == 0):
                    print(f"  Created {len(columns)}/{total} columns...")
            else:
                print(f"  ❌ Failed to create column {i}-{j}: {response.status_code}")
    
    return columns


def test_performance(num_columns: int, test_name: str = ""):
    """
    パフォーマンステスト
    
    Args:
        num_columns: 柱の数（100, 400, 900）
        test_name: テスト名
    """
    print(f"\n{'='*70}")
    print(f"Performance Test: {num_columns} columns {test_name}")
    print(f"{'='*70}")
    
    # プロジェクト作成
    project_data = {
        "name": f"Perf Test {num_columns} {test_name}",
        "description": f"Testing with {num_columns} columns"
    }
    
    response = requests.post(f"{API_BASE}/projects/", json=project_data, timeout=10)
    if response.status_code != 200:
        print(f"❌ Failed to create project: {response.text}")
        return
    
    project_id = response.json()["id"]
    print(f"Project ID: {project_id}")
    
    # グリッドサイズを計算
    grid_size = int(num_columns ** 0.5)
    
    # 柱を作成
    print(f"\n📝 Phase 1: Creating columns...")
    start_time = time.time()
    
    columns = generate_grid_columns(project_id, grid_size, grid_size)
    
    creation_time = time.time() - start_time
    print(f"✅ Created {len(columns)} columns in {creation_time:.2f}s")
    print(f"   Average: {creation_time / len(columns):.3f}s per column")
    
    # 型枠計算を実行
    print(f"\n🔢 Phase 2: Calculating formwork...")
    start_time = time.time()
    
    try:
        calc_response = requests.post(
            f"{API_BASE}/spatial/calculate/{project_id}",
            timeout=300  # 5分のタイムアウト
        )
        
        calculation_time = time.time() - start_time
        
        if calc_response.status_code == 200:
            print(f"✅ Calculation successful in {calculation_time:.2f}s")
            
            result = calc_response.json()
            total_area = result.get("total_formwork_area_sqm", 0)
            print(f"   Total formwork area: {total_area:.2f} ㎡")
            print(f"   Average: {calculation_time / len(columns):.3f}s per column")
        else:
            print(f"❌ Calculation failed: {calc_response.status_code}")
            print(f"   Response: {calc_response.text[:500]}")
            calculation_time = 0
    
    except requests.exceptions.Timeout:
        calculation_time = 300
        print(f"❌ Calculation timed out after {calculation_time}s")
    except Exception as e:
        calculation_time = 0
        print(f"❌ Calculation error: {e}")
    
    # サマリー
    print(f"\n📊 Summary:")
    print(f"   Columns: {len(columns)}")
    print(f"   Creation time: {creation_time:.2f}s")
    print(f"   Calculation time: {calculation_time:.2f}s")
    print(f"   Total time: {creation_time + calculation_time:.2f}s")
    
    # 目標との比較
    targets = {
        100: 5,
        400: 20,
        900: 60
    }
    
    if num_columns in targets:
        target_time = targets[num_columns]
        if calculation_time > 0 and calculation_time <= target_time:
            print(f"   ✅ PASS: {calculation_time:.2f}s <= {target_time}s (target)")
        elif calculation_time > 0:
            print(f"   ⚠️ SLOW: {calculation_time:.2f}s > {target_time}s (target)")
            print(f"   Need optimization: {calculation_time - target_time:.2f}s over target")
        else:
            print(f"   ❌ FAIL: Calculation failed or timed out")


if __name__ == "__main__":
    print("🚀 Large-Scale Performance Test")
    print("Testing formwork calculation with mansion-scale datasets")
    
    # 段階的にテスト
    test_performance(100, "(Small Mansion)")
    
    # ユーザーに続行を確認
    print(f"\n{'='*70}")
    response = input("Continue with 400 columns test? (y/n): ")
    if response.lower() == 'y':
        test_performance(400, "(Medium Mansion)")
        
        print(f"\n{'='*70}")
        response = input("Continue with 900 columns test? (y/n): ")
        if response.lower() == 'y':
            test_performance(900, "(Large Mansion)")
    
    print(f"\n{'='*70}")
    print("Performance test completed!")
