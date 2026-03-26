
import urllib.request
import urllib.error
import json
import sys
import time

def check_url(url, name, expected_status=200):
    print(f"Checking {name} ({url})...")
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=5) as response:
            if response.status == expected_status:
                print(f"✅ {name} is UP (Status: {response.status})")
                return True
            else:
                print(f"❌ {name} returned unexpected status: {response.status}")
                return False
    except urllib.error.URLError as e:
        print(f"❌ {name} failed: {e}")
        return False
    except Exception as e:
        print(f"❌ {name} error: {e}")
        return False

def run_tests():
    print("=== System Integration Test ===")
    
    # 1. Backend Health
    backend_ok = check_url("http://localhost:8085/docs", "Backend Docs (Port 8085)")
    if not backend_ok:
        print("⚠️ Retrying Port 8000...")
        backend_ok = check_url("http://localhost:8000/docs", "Backend Docs (Port 8000)")
    
    # 2. API Readiness (Projects)
    api_ok = False
    base_url = "http://localhost:8085" if check_url("http://localhost:8085/docs", "Check 8085") else "http://localhost:8000"
    
    if backend_ok:
        api_ok = check_url(f"{base_url}/api/projects", "Projects API")
        
    # 3. Slab Step API
    slab_ok = False
    project_id = "00000000-0000-0000-0000-000000000001"
    if api_ok:
        slab_ok = check_url(f"{base_url}/api/slab-steps/{project_id}", "Slab Steps API")

    # 4. Frontend Health
    frontend_ok = check_url("http://localhost:3000", "Frontend (Next.js)")

    print("\n=== Test Summary ===")
    print(f"Backend:  {'✅ PASS' if backend_ok else '❌ FAIL'}")
    print(f"API:      {'✅ PASS' if api_ok else '❌ FAIL'}")
    print(f"SlabStep: {'✅ PASS' if slab_ok else '❌ FAIL'}")
    print(f"Frontend: {'✅ PASS' if frontend_ok else '❌ FAIL'}")
    
    if backend_ok and frontend_ok and slab_ok:
        print("\n🎉 ALL SYSTEMS GO!")
        sys.exit(0)
    else:
        print("\n💥 SYSTEM ISSUES DETECTED")
        sys.exit(1)

if __name__ == "__main__":
    run_tests()
