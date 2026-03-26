import requests
import json
import uuid

# Configuration
API_BASE = "http://localhost:8085/api"
PROJECT_ID = "00000000-0000-0000-0000-000000000001" # Default Demo Project

def get_valid_project_id():
    try:
        response = requests.get(f"{API_BASE}/projects")
        projects = response.json()
        if projects:
            return projects[0]['id']
        else:
            return None
    except:
        return None

def test_sync_estimation_items():
    # Get valid project ID
    real_project_id = get_valid_project_id()
    if not real_project_id:
        print("❌ No projects found. Cannot run test.")
        return

    PROJECT_ID = real_project_id
    print(f"🚀 Testing Sync Estimation Items for Project: {PROJECT_ID}")
    
    # 1. Create simulated items (as if coming from Frontend)
    items = [
        {
            "project_id": PROJECT_ID,
            "name": "E2E Test Wall",
            "unit": "m2",
            "quantity": 100.0,
            "unit_price": 5000,
            "material_cost": 250000,
            "labor_cost": 250000,
            "expense_cost": 0,
            "is_compound": False,
            "is_locked": True,
            "shape_type": "rectangle",
            "shape_data": {"width": 10, "height": 10}
        },
        {
            "project_id": PROJECT_ID,
            "name": "E2E Test Column",
            "unit": "m2",
            "quantity": 20.0,
            "unit_price": 6000,
            "material_cost": 60000,
            "labor_cost": 60000,
            "expense_cost": 0,
            "is_compound": False,
            "is_locked": True,
            "shape_type": "rectangle",
            "shape_data": {"width": 5, "height": 4}
        }
    ]
    
    # 2. Call Sync API
    url = f"{API_BASE}/estimation/sync/{PROJECT_ID}"
    print(f"📡 Sending POST request to: {url}")
    
    try:
        response = requests.post(url, json=items)
        if response.status_code == 200:
            print("✅ Sync successful!")
            synced_items = response.json()
            print(f"📦 Synced {len(synced_items)} items.")
            
            # Verify data
            for item in synced_items:
                print(f"   - {item['name']}: {item['quantity']}{item['unit']} (ID: {item['id']})")
                
            # 3. Verify Persistence (Fetch again)
            print("🔍 Verifying persistence via GET...")
            get_response = requests.get(f"{API_BASE}/estimation?project_id={PROJECT_ID}")
            fetched_items = get_response.json()
            
            if len(fetched_items) == len(items):
                print("✅ Persistence verified! Item count matches.")
            else:
                print(f"❌ Persistence mismatch. Expected {len(items)}, got {len(fetched_items)}")
                
        else:
            print(f"❌ Sync failed with status: {response.status_code}")
            print(response.text)
            
    except Exception as e:
        print(f"❌ Connection failed: {e}")

if __name__ == "__main__":
    test_sync_estimation_items()
