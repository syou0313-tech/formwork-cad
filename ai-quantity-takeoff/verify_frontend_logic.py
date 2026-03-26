import requests
import json
import sys

API_BASE = "http://localhost:8085"

def verify():
    print("🚀 Starting Frontend Logic Verification...")

    # 1. List Projects
    try:
        resp = requests.get(f"{API_BASE}/api/projects/")
        projects = resp.json()
        if not projects:
            print("❌ No projects found. Run seed data first.")
            return
        
        project_id = projects[0]['id']
        print(f"✅ Using Project: {project_id} ({projects[0]['name']})")
    except Exception as e:
        print(f"❌ Failed to list projects: {e}")
        return

    # 2. Fetch Estimation Items
    items = []
    try:
        # Fixed: Backend uses query param ?project_id=... NOT path param
        resp = requests.get(f"{API_BASE}/api/estimation/", params={'project_id': project_id})
        items = resp.json()
        print(f"✅ Fetched {len(items)} items from DB")
        
        if len(items) == 0:
            print("⚠️ No items in DB. Cannot reconstruct geometry. Creating mock item with geometry...")
            # Create a mock item with shape_data to test logic
            mock_shape = {
                "polygon_vertices": [{"x":0, "y":0}, {"x":5, "y":0}, {"x":5, "y":4}, {"x":0, "y":4}],
                "category": "living",
                "detected_materials": ["rc"],
                "ceiling_height": 2.5
            }
            create_payload = {
                "project_id": project_id,
                "name": "Mock Room",
                "unit": "m2",
                "quantity": 20,
                "unit_price": 1000,
                "shape_type": "room",
                "shape_data": mock_shape
            }
            resp = requests.post(f"{API_BASE}/api/estimation/", json=create_payload)
            items = [resp.json()]
            print("✅ Created mock item for verification")

    except Exception as e:
        print(f"❌ Failed to fetch items: {e}")
        return

    if len(items) > 0:
        print(f"DEBUG: First item type: {type(items[0])}")
        print(f"DEBUG: First item content: {items[0]}")

    # 3. Simulate Frontend Reconstruction Logic
    rooms = []
    features = []
    
    print("🔍 Reconstructing Geometry from items...")
    for item in items:
        if not isinstance(item, dict):
            print(f"⚠️ Skipping non-dict item: {item}")
            continue

        if item.get('shape_type') == 'room' and item.get('shape_data'):
            try:
                data = item['shape_data']
                if isinstance(data, str):
                    data = json.loads(data)
                
                # Check required fields
                if 'polygon_vertices' in data:
                    rooms.append({
                        "id": item.get('source_id') or item['id'],
                        "name": item['name'],
                        "category": data.get('category', 'other'),
                        "polygon_vertices": data['polygon_vertices'],
                        "detected_materials": data.get('detected_materials', []),
                        "ceiling_height": data.get('ceiling_height', 2.5)
                    })
            except Exception as e:
                print(f"⚠️ Failed to parse room {item['id']}: {e}")

    print(f"✅ Reconstructed {len(rooms)} rooms")

    if len(rooms) == 0:
        print("❌ Verification halted: No rooms found to recalculate")
        return

    # 4. Construct Recalculation Request
    payload = {
        "scale_info": {
            "raw_text": "1/100",
            "pixels_per_meter": 100
        },
        "rooms": rooms,
        "features": [],
        "mlit_settings": {
            "enabled": True,
            "opening_threshold_sqm": 0.5
        },
        "formwork_settings": {
            "reuse_count": 5, # Change from default 3 to 5 to verify impact
            "formwork_type": "wall" 
        }
    }

    # 5. Call API
    print("📡 Calling POST /recalculate...")
    try:
        resp = requests.post(f"{API_BASE}/api/estimation/recalculate", json=payload)
        if resp.status_code != 200:
            print(f"❌ API Error: {resp.status_code} - {resp.text}")
            return
        
        result = resp.json()
        print("✅ API Response Received")
        
        # 6. Verify Result
        cost = result.get('formwork_cost')
        if not cost:
             print("❌ Result missing formwork_cost")
             return
             
        print(f"📊 Result Cost: ¥{cost['total_cost']:,}")
        print(f"   Reuse Count: {cost['reuse_count']}")
        
        if cost['reuse_count'] == 5:
            print("✅ Verification SUCCESS: Reuse count setting was respected!")
        else:
            print(f"❌ Verification FAILED: Reuse count mismatch (Expected 5, Got {cost['reuse_count']})")
            
    except Exception as e:
        print(f"❌ API Call Failed: {e}")

if __name__ == "__main__":
    verify()
