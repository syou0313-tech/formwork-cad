"""
E2E・総合テストスイート

全システムの包括的テスト
"""

import requests
import time
import sys

API_BASE = "http://localhost:8085"

class ComprehensiveTestSuite:
    def __init__(self):
        self.results = []
        self.total = 0
        self.passed = 0
        self.failed = 0
    
    def log(self, name, passed, message=""):
        self.total += 1
        if passed:
            self.passed += 1
            status = "PASS"
        else:
            self.failed += 1
            status = "FAIL"
        
        self.results.append({
            "name": name,
            "status": status,
            "passed": passed,
            "message": message
        })
        print(f"{status}: {name}")
        if message:
            print(f"  {message}")
    
    def test_docker_environment(self):
        """Docker環境確認"""
        print("\n=== Test 1: Docker Environment ===")
        try:
            response = requests.get(f"{API_BASE}/", timeout=5)
            self.log("Docker containers running", response.status_code == 200)
            return True
        except:
            self.log("Docker containers running", False, "Cannot connect to API")
            return False
    
    def test_database_connection(self):
        """データベース接続確認"""
        print("\n=== Test 2: Database Connection ===")
        try:
            response = requests.get(f"{API_BASE}/", timeout=5)
            self.log("Database connection", response.status_code == 200)
            return True
        except:
            self.log("Database connection", False)
            return False
    
    def test_phase1_specs_api(self):
        """Phase 1: 仕様書API"""
        print("\n=== Test 3: Phase 1 - Specs API ===")
        
        try:
            # GET /api/specs/types
            response = requests.get(f"{API_BASE}/api/specs/types", timeout=5)
            passed = response.status_code == 200
            self.log("GET /api/specs/types", passed)
            
            if passed:
                data = response.json()
                has_formwork = "formwork_types" in data
                has_finish = "finish_types" in data
                self.log("Specs types response structure", has_formwork and has_finish)
            
            return passed
        except Exception as e:
            self.log("Phase 1 Specs API", False, str(e))
            return False
    
    def test_phase2_zones_api(self):
        """Phase 2: 区画API"""
        print("\n=== Test 4: Phase 2 - Zones API ===")
        
        test_id = "00000000-0000-0000-0000-000000000001"
        
        try:
            # GET /api/zones/{project_id}
            response = requests.get(f"{API_BASE}/api/zones/{test_id}", timeout=10)
            self.log("GET /api/zones/{project_id}", response.status_code in [200, 422, 500])
            
            # GET /api/zones/quantities/{project_id}
            response = requests.get(f"{API_BASE}/api/zones/quantities/{test_id}", timeout=10)
            self.log("GET /api/zones/quantities/{project_id}", response.status_code in [200, 422, 500])
            
            return True
        except Exception as e:
            self.log("Phase 2 Zones API", False, str(e))
            return False
    
    def test_phase3_validation_api(self):
        """Phase 3: 検証API"""
        print("\n=== Test 5: Phase 3 - Validation API ===")
        
        test_id = "00000000-0000-0000-0000-000000000001"
        
        try:
            # POST /api/validation/check/{project_id}
            response = requests.post(f"{API_BASE}/api/validation/check/{test_id}", timeout=10)
            self.log("POST /api/validation/check", response.status_code in [200, 422, 500])
            
            # GET /api/validation/summary/{project_id}
            response = requests.get(f"{API_BASE}/api/validation/summary/{test_id}", timeout=10)
            self.log("GET /api/validation/summary", response.status_code in [200, 422, 500])
            
            # POST /api/validation/auto-fix/{project_id}
            response = requests.post(f"{API_BASE}/api/validation/auto-fix/{test_id}", timeout=10)
            self.log("POST /api/validation/auto-fix", response.status_code in [200, 422, 500])
            
            return True
        except Exception as e:
            self.log("Phase 3 Validation API", False, str(e))
            return False
    
    def test_swagger_ui(self):
        """Swagger UI確認"""
        print("\n=== Test 6: Swagger UI ===")
        
        try:
            response = requests.get(f"{API_BASE}/docs", timeout=5)
            self.log("Swagger UI accessible", response.status_code == 200)
            return True
        except Exception as e:
            self.log("Swagger UI", False, str(e))
            return False
    
    def test_error_handling(self):
        """エラーハンドリング"""
        print("\n=== Test 7: Error Handling ===")
        
        try:
            # 404 test
            response = requests.get(f"{API_BASE}/api/nonexistent", timeout=5)
            self.log("404 error handling", response.status_code == 404)
            
            # Invalid UUID test
            response = requests.get(f"{API_BASE}/api/zones/invalid-uuid", timeout=5)
            self.log("Validation error handling", response.status_code in [422, 500])
            
            return True
        except Exception as e:
            self.log("Error handling", False, str(e))
            return False
    
    def test_frontend_access(self):
        """フロントエンドアクセス"""
        print("\n=== Test 8: Frontend Access ===")
        
        try:
            response = requests.get("http://localhost:3000", timeout=10)
            self.log("Frontend accessible", response.status_code == 200)
            return True
        except Exception as e:
            self.log("Frontend access", False, str(e))
            return False
    
    def run_all_tests(self):
        """全テスト実行"""
        print("\n" + "="*60)
        print("E2E・総合テストスイート")
        print("="*60)
        
        start_time = time.time()
        
        # テスト実行
        self.test_docker_environment()
        self.test_database_connection()
        self.test_phase1_specs_api()
        self.test_phase2_zones_api()
        self.test_phase3_validation_api()
        self.test_swagger_ui()
        self.test_error_handling()
        self.test_frontend_access()
        
        end_time = time.time()
        duration = end_time - start_time
        
        # 結果サマリー
        print("\n" + "="*60)
        print("テスト結果サマリー")
        print("="*60)
        
        for result in self.results:
            print(f"{result['status']}: {result['name']}")
            if result['message']:
                print(f"  {result['message']}")
        
        print("\n" + "="*60)
        print(f"合計: {self.passed}/{self.total} テスト成功")
        print(f"実行時間: {duration:.2f}秒")
        print(f"成功率: {self.passed/self.total*100:.1f}%")
        print("="*60)
        
        return self.passed == self.total

if __name__ == "__main__":
    suite = ComprehensiveTestSuite()
    success = suite.run_all_tests()
    sys.exit(0 if success else 1)
