import requests
import json
import uuid
import sys
import datetime

# Configuration
API_BASE = "http://localhost:8085/api"
LOG_FILE = "verify.log"

def log(msg):
    timestamp = datetime.datetime.now().strftime("%H:%M:%S")
    line = f"[{timestamp}] {msg}"
    print(line)
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(line + "\n")

def get_valid_project_id():
    try:
        response = requests.get(f"{API_BASE}/projects", timeout=5)
        projects = response.json()
        if projects:
            return projects[0]['id']
        else:
            return None
    except Exception as e:
        log(f"Project fetch error: {e}")
        return None

def verify_full_flow():
    with open(LOG_FILE, "w") as f:
        f.write(f"--- Verification Started at {datetime.datetime.now()} ---\n")

    log("1. Setup Project")
    project_id = get_valid_project_id()
    if not project_id:
        log("❌ No projects found.")
        return
    log(f"🚀 Verifying Full Flow for Project: {project_id}")

    # 2. Recalculate (Simulate Preview)
    log("🔄 Step 1: Calling /recalculate...")
    
    recalc_request = {
        "scale_info": {"pixels_per_meter": 100, "raw_text": "1:100"},
        "rooms": [
            {
                "id": str(uuid.uuid4()),
                "category": "living",
                "name": "Living Room",
                "polygon_vertices": [{"x": 0, "y": 0}, {"x": 500, "y": 0}, {"x": 500, "y": 500}, {"x": 0, "y": 500}],
                "confidence": 1.0
            }
        ],
        "features": [],
        "mlit_settings": {"opening_deduction": "mlit"},
        "formwork_settings": {"reuse_count": 3}
    }
    
    try:
        resp = requests.post(f"{API_BASE}/estimation/recalculate", json=recalc_request, timeout=30)
        
        if resp.status_code != 200:
            log(f"❌ Recalculation failed: {resp.status_code} {resp.text}")
            return
        
        takeoff_result = resp.json()
        log("✅ Recalculation successful API call.")
        
        cost = takeoff_result.get('formwork_cost')
        if not cost:
            log("❌ No cost in result.")
            return

        log(f"   Calculated Area: {cost.get('area_sqm')} m2")
        log(f"   Total Cost: {cost.get('total_cost')}")

        # 3. Simulate Frontend Logic (Map Result -> Items)
        log("🔄 Step 2: Mapping result to Estimation Items...")
        
        items_to_sync = [
            {
                "project_id": project_id,
                "name": "型枠工事 (再計算結果)",
                "unit": "式",
                "quantity": 1,
                "unit_price": cost['total_cost'],
                "is_compound": True,
                "is_locked": True,
                "id": str(uuid.uuid4())
            },
            {
                "project_id": project_id,
                "name": f"材料費 (転用{cost['reuse_count']}回)",
                "unit": "m2",
                "quantity": cost['area_sqm'],
                "unit_price": cost['depreciation_cost'],
                "is_compound": False,
                "is_locked": True
            }
        ]
        
        # 4. Save (Sync)
        log("🔄 Step 3: Calling /sync (Commit)...")
        sync_resp = requests.post(f"{API_BASE}/estimation/sync/{project_id}", json=items_to_sync, timeout=30)
        
        if sync_resp.status_code != 200:
            log(f"❌ Sync failed: {sync_resp.status_code} {sync_resp.text}")
            return
            
        log("✅ Sync successful.")
        
        # 5. Verify Persistence
        log("🔄 Step 4: Verifying DB state...")
        get_resp = requests.get(f"{API_BASE}/estimation?project_id={project_id}", timeout=10)
        saved_items = get_resp.json()
        
        if len(saved_items) == len(items_to_sync):
            log(f"✅ Full Flow Verified! Saved {len(saved_items)} items successfully.")
        else:
            log(f"❌ Persistence mismatch. Expected {len(items_to_sync)}, got {len(saved_items)}")
            
    except Exception as e:
        log(f"❌ Exception: {e}")

if __name__ == "__main__":
    verify_full_flow()
