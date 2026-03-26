import requests
import sys

def test_api():
    """コンテナ内部からAPIをテスト"""
    tests = [
        ("Root", "http://localhost:8000/"),
        ("Health Check Isolated", "http://localhost:8000/api/health-check-isolated"),
    ]
    
    for name, url in tests:
        try:
            print(f"\n🔍 Testing: {name}")
            print(f"   URL: {url}")
            response = requests.get(url, timeout=5)
            print(f"   ✅ Status: {response.status_code}")
            print(f"   📄 Response: {response.text[:200]}")
        except requests.exceptions.Timeout:
            print(f"   ❌ TIMEOUT after 5 seconds")
            return False
        except Exception as e:
            print(f"   ❌ ERROR: {e}")
            return False
    
    return True

if __name__ == "__main__":
    success = test_api()
    sys.exit(0 if success else 1)
