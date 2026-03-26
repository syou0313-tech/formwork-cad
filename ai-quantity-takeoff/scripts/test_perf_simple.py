"""
簡易版パフォーマンステスト - 結果をファイルに保存
"""
import requests
import time
import json

API_BASE = "http://localhost:8085/api"
RESULT_FILE = "C:/Users/syou/.gemini/antigravity/brain/bf5f9a12-039a-40e7-8d2d-2b74cecccbfb/performance_test_result.txt"

def test_performance():
    results = []
    results.append("="*70)
    results.append("Performance Test: 100 columns (10x10 grid)")
    results.append("="*70)
    
    # プロジェクト作成
    project_data = {"name": "Perf Test 100", "description": "Performance test"}
    response = requests.post(f"{API_BASE}/projects/", json=project_data, timeout=10)
    
    if response.status_code != 200:
        results.append("❌ Failed to create project")
        with open(RESULT_FILE, "w", encoding="utf-8") as f:
            f.write("\n".join(results))
        return
    
    project_id = response.json()["id"]
    results.append(f"Project ID: {project_id}")
    
    # 柱を作成
    results.append("\n📝 Creating 100 columns...")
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
    
    creation_time = time.time() - start_time
    results.append(f"✅ Created {columns_created} columns in {creation_time:.2f}s")
    results.append(f"   Average: {creation_time / columns_created:.4f}s per column")
    
    # 型枠計算
    results.append("\n🔢 Calculating formwork...")
    start_time = time.time()
    
    try:
        calc_response = requests.post(
            f"{API_BASE}/spatial/calculate/{project_id}",
            timeout=60
        )
        
        calculation_time = time.time() - start_time
        
        if calc_response.status_code == 200:
            results.append(f"✅ Calculation successful in {calculation_time:.2f}s")
            
            result = calc_response.json()
            total_area = result.get("total_formwork_area_sqm", 0)
            results.append(f"   Total formwork area: {total_area:.2f} ㎡")
            results.append(f"   Average: {calculation_time / columns_created:.4f}s per column")
            
            # 目標との比較
            target_time = 5.0
            results.append(f"\n📊 Performance Analysis:")
            results.append(f"   Target: {target_time}s")
            results.append(f"   Actual: {calculation_time:.2f}s")
            
            if calculation_time <= target_time:
                results.append(f"   ✅ PASS: Within target")
            else:
                results.append(f"   ⚠️ SLOW: {calculation_time - target_time:.2f}s over target")
                results.append(f"   Optimization needed!")
        else:
            results.append(f"❌ Calculation failed: {calc_response.status_code}")
    
    except Exception as e:
        results.append(f"❌ Error: {e}")
    
    results.append("\n" + "="*70)
    
    # 結果をファイルに保存
    with open(RESULT_FILE, "w", encoding="utf-8") as f:
        f.write("\n".join(results))
    
    # コンソールにも出力
    for line in results:
        print(line)

if __name__ == "__main__":
    test_performance()
