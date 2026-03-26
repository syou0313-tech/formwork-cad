
import requests
import json

BASE_URL = "http://localhost:8000"
PROJECT_ID = "00000000-0000-0000-0000-000000000000"

def test_api():
    print(f"Testing API for Project {PROJECT_ID}...")
    
    # 1. Check Project Existence
    try:
        resp = requests.get(f"{BASE_URL}/api/projects/{PROJECT_ID}")
        print(f"Project Fetch Status: {resp.status_code}")
        if resp.status_code == 200:
            print("  -> Project found (OK)")
        else:
            print(f"  -> Project NOT found! Body: {resp.text}")
            return
    except Exception as e:
        print(f"  -> Connection failed: {e}")
        return

    # 2. Check Columns Data
    try:
        url = f"{BASE_URL}/api/spatial/columns/{PROJECT_ID}"
        print(f"Fetching columns from: {url}")
        resp = requests.get(url)
        print(f"Columns Fetch Status: {resp.status_code}")
        
        if resp.status_code == 200:
            data = resp.json()
            print(f"  -> Fetched {len(data)} columns")
            if len(data) > 0:
                print(f"  -> Sample[0]: {json.dumps(data[0], ensure_ascii=False)[:100]}...")
        else:
            print(f"  -> Failed to fetch columns. Body: {resp.text}")

    except Exception as e:
        print(f"  -> Request failed: {e}")

if __name__ == "__main__":
    test_api()
