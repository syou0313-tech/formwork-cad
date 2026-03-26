"""
自動実行版パフォーマンステスト
100部材でのベースライン測定
"""
import requests
import time

API_BASE = "http://localhost:8085/api"

def test_100_columns():
    """100部材のパフォーマンステスト"""
    print("="*70)
    print("Performance Test: 100 columns (10x10 grid)")
    print("="*70)
    
    # プロジェクト作成
    project_data = {
        "name": "Perf Test 100 columns",
        "description": "Baseline performance test"
    }
    
    response = requests.post(f"{API_BASE}/projects/", json=project_data, timeout=10)
    if response.status_code != 200:
        print(f"❌ Failed to create project")
        return
    
    project_id = response.json()["id"]
    print(f"Project ID: {project_id}")
    
    # 100本の柱を作成（10x10グリッド）
    print(f"\n📝 Creating 100 columns...")
    start_time = time.time()
    
    columns_created = 0
    for i in range(10):
        for j in range(10):
            x = j * 5.0
            y = i * 5.0
            
            column_data = {
                "project_id": project_id,
                "geometry": f"POLYGON(({x} {y}, {x+0.5} {y}, {x+0.5} {y+0.5}, {x} {y+0.5}, {x} {y}))",
                "width_mm": 500,
                "depth_mm": 500,
                "height_mm": 3000,
                "column_type_name": f"C{i}-{j}"
            }
            
            response = requests.post(f"{API_BASE}/spatial/columns", json=column_data, timeout=10)
            if response.status_code == 200:
                columns_created += 1
                if columns_created % 20 == 0:
                    print(f"  Created {columns_created}/100 columns...")
    
    creation_time = time.time() - start_time
    print(f"✅ Created {columns_created} columns in {creation_time:.2f}s")
    print(f"   Average: {creation_time / columns_created:.3f}s per column")
    
    # 型枠計算を実行
    print(f"\n🔢 Calculating formwork...")
    start_time = time.time()
    
    try:
        calc_response = requests.post(
            f"{API_BASE}/spatial/calculate/{project_id}",
            timeout=60
        )
        
        calculation_time = time.time() - start_time
        
        if calc_response.status_code == 200:
            print(f"✅ Calculation successful in {calculation_time:.2f}s")
            
            result = calc_response.json()
            total_area = result.get("total_formwork_area_sqm", 0)
            print(f"   Total formwork area: {total_area:.2f} ㎡")
            print(f"   Average: {calculation_time / columns_created:.3f}s per column")
            
            # 目標との比較
            target_time = 5.0
            if calculation_time <= target_time:
                print(f"\n✅ PASS: {calculation_time:.2f}s <= {target_time}s (target)")
            else:
                print(f"\n⚠️ SLOW: {calculation_time:.2f}s > {target_time}s (target)")
                print(f"   Need optimization: {calculation_time - target_time:.2f}s over target")
        else:
            print(f"❌ Calculation failed: {calc_response.status_code}")
            print(f"   Response: {calc_response.text[:500]}")
    
    except requests.exceptions.Timeout:
        print(f"❌ Calculation timed out after 60s")
    except Exception as e:
        print(f"❌ Calculation error: {e}")
    
    print(f"\n{'='*70}")
    print("Test completed!")

if __name__ == "__main__":
    test_100_columns()
