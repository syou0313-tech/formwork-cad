import requests
import json
import time

API_URL = "http://localhost:8085/api/projects"

def test_projects_api():
    print("[INFO] Testing Projects API...")
    
    # 1. Create Project
    payload = {"name": "Test Project 1", "description": "Created by verification script"}
    try:
        res = requests.post(f"{API_URL}/", json=payload)
        if res.status_code == 200:
            data = res.json()
            print(f"[OK] Project Created: {data['id']} - {data['name']}")
        else:
            print(f"[FAIL] Creation Failed: {res.status_code} {res.text}")
            return
    except Exception as e:
        print(f"[FAIL] Connection Error: {e}")
        return

    # 2. List Projects
    try:
        res = requests.get(f"{API_URL}/")
        if res.status_code == 200:
            projects = res.json()
            print(f"[OK] List Projects: Found {len(projects)} projects")
            found = any(p['name'] == "Test Project 1" for p in projects)
            if found:
                print("[OK] Newly created project found in list")
            else:
                print("[FAIL] Newly created project NOT found in list")
        else:
            print(f"[FAIL] List Failed: {res.status_code} {res.text}")
    except Exception as e:
        print(f"[FAIL] Connection Error: {e}")

if __name__ == "__main__":
    # Wait a bit for container to be ready if it was just restarting
    test_projects_api()
