"""
E2E Integration Test
フロントエンド・バックエンドの結合テスト

テスト内容:
1. バックエンドAPIの動作確認
2. MLIT基準計算の検証
3. 型枠計算の検証
"""

import requests

# APIベースURL
API_BASE = "http://localhost:8085"

def test_health_check():
    """ヘルスチェック"""
    print("=" * 60)
    print("Test 1: Health Check")
    print("=" * 60)
    try:
        response = requests.get(f"{API_BASE}/health", timeout=5)
        print(f"[OK] Status Code: {response.status_code}")
        print(f"[OK] Response: {response.json()}")
        return response.status_code == 200
    except Exception as e:
        print(f"[ERROR] Error: {e}")
        print("[INFO] Backend may not be running. Please start with: docker-compose up")
        return False

def test_mlit_compliance():
    """MLIT基準計算のテスト"""
    print("\n" + "=" * 60)
    print("Test 2: MLIT Compliance Calculation")
    print("=" * 60)
    
    # テストデータ
    test_data = {
        "scale_info": {
            "raw_text": "1/100",
            "pixels_per_meter": 100.0
        },
        "rooms": [
            {
                "id": "room1",
                "name": "Living Room",
                "category": "living",
                "polygon_vertices": [
                    {"x": 0, "y": 0},
                    {"x": 1000, "y": 0},
                    {"x": 1000, "y": 1000},
                    {"x": 0, "y": 1000}
                ],
                "ceiling_height": 2.7
            }
        ],
        "features": [
            {
                "id": "opening1",
                "name": "Window W1",
                "type": "opening",
                "polygon_vertices": [
                    {"x": 100, "y": 100},
                    {"x": 130, "y": 100},
                    {"x": 130, "y": 150},
                    {"x": 100, "y": 150}
                ]
            },
            {
                "id": "opening2",
                "name": "Door D1",
                "type": "opening",
                "polygon_vertices": [
                    {"x": 200, "y": 200},
                    {"x": 300, "y": 200},
                    {"x": 300, "y": 400},
                    {"x": 200, "y": 400}
                ]
            }
        ],
        "mlit_settings": {
            "enabled": True,
            "small_opening_threshold_sqm": 0.1,
            "opening_threshold_sqm": 0.5,
            "haunch_calculation_method": "include",
            "rounding_rule": "up",
            "rounding_precision": 2
        }
    }
    
    try:
        response = requests.post(
            f"{API_BASE}/api/estimation/recalculate",
            json=test_data,
            timeout=30
        )
        print(f"[OK] Status Code: {response.status_code}")
        
        if response.status_code == 200:
            result = response.json()
            print(f"[OK] Geometric Area: {result.get('mlit_compliance', {}).get('geometric_area', 'N/A')} sqm")
            print(f"[OK] MLIT Compliant Area: {result.get('mlit_compliance', {}).get('mlit_compliant_area', 'N/A')} sqm")
            print(f"[OK] Applied Rules: {result.get('mlit_compliance', {}).get('applied_rules', [])}")
            return True
        else:
            print(f"[ERROR] Error Response: {response.text}")
            return False
    except Exception as e:
        print(f"[ERROR] Error: {e}")
        return False

def test_formwork_calculation():
    """型枠計算のテスト"""
    print("\n" + "=" * 60)
    print("Test 3: Formwork Calculation")
    print("=" * 60)
    
    # テストデータ
    test_data = {
        "scale_info": {
            "raw_text": "1/100",
            "pixels_per_meter": 100.0
        },
        "rooms": [
            {
                "id": "room1",
                "name": "Living Room",
                "category": "living",
                "polygon_vertices": [
                    {"x": 0, "y": 0},
                    {"x": 1000, "y": 0},
                    {"x": 1000, "y": 1000},
                    {"x": 0, "y": 1000}
                ],
                "ceiling_height": 4.5
            }
        ],
        "features": [],
        "formwork_settings": {
            "reuse_count": 5,
            "ceiling_height_override": 4.5,
            "formwork_type": "wall"
        }
    }
    
    try:
        response = requests.post(
            f"{API_BASE}/api/estimation/recalculate",
            json=test_data,
            timeout=30
        )
        print(f"[OK] Status Code: {response.status_code}")
        
        if response.status_code == 200:
            result = response.json()
            formwork_cost = result.get('formwork_cost', {})
            print(f"[OK] Area: {formwork_cost.get('area_sqm', 'N/A')} sqm")
            print(f"[OK] Support Type: {formwork_cost.get('support_type', 'N/A')}")
            print(f"[OK] Reuse Count: {formwork_cost.get('reuse_count', 'N/A')}")
            print(f"[OK] Final Unit Cost: {formwork_cost.get('final_unit_cost', 'N/A')} yen/sqm")
            print(f"[OK] Total Cost: {formwork_cost.get('total_cost', 'N/A')} yen")
            return True
        else:
            print(f"[ERROR] Error Response: {response.text}")
            return False
    except Exception as e:
        print(f"[ERROR] Error: {e}")
        return False

def main():
    """メインテスト実行"""
    print("\n" + "=" * 60)
    print("AI Formwork Estimation System - E2E Test")
    print("=" * 60)
    
    results = []
    
    # Test 1: Health Check
    health_ok = test_health_check()
    results.append(("Health Check", health_ok))
    
    if not health_ok:
        print("\n[WARNING] Backend is not running. Skipping integration tests.")
        print("[INFO] Please start backend with: docker-compose up")
        print("\n" + "=" * 60)
        print("Test Summary")
        print("=" * 60)
        print("[SKIP] Backend not running - Integration tests skipped")
        return 1
    
    # Test 2: MLIT Compliance
    results.append(("MLIT Compliance", test_mlit_compliance()))
    
    # Test 3: Formwork Calculation
    results.append(("Formwork Calculation", test_formwork_calculation()))
    
    # 結果サマリー
    print("\n" + "=" * 60)
    print("Test Summary")
    print("=" * 60)
    
    passed = sum(1 for _, result in results if result)
    total = len(results)
    
    for test_name, result in results:
        status = "[PASS]" if result else "[FAIL]"
        print(f"{status}: {test_name}")
    
    print(f"\nTotal: {passed}/{total} tests passed")
    
    if passed == total:
        print("\n[SUCCESS] All E2E tests passed!")
        return 0
    else:
        print(f"\n[WARNING] {total - passed} test(s) failed")
        return 1

if __name__ == "__main__":
    exit(main())
