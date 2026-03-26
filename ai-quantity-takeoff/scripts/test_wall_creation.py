"""
壁作成APIの直接テスト
"""
import requests
import uuid

API_BASE = "http://localhost:8085/api"

# プロジェクトを作成
project_payload = {
    "name": f"Wall Test {uuid.uuid4().hex[:8]}",
    "description": "Direct wall creation test"
}

print("Creating project...")
project_res = requests.post(f"{API_BASE}/projects/", json=project_payload)
print(f"Status: {project_res.status_code}")
print(f"Response: {project_res.json()}")

if project_res.status_code == 200:
    project_id = project_res.json()["id"]
    print(f"Project ID: {project_id}")
    
    # 壁を作成
    wall_payload = {
        "project_id": project_id,
        "geometry": "POLYGON((-1 0.2, 2 0.2, 2 0.3, -1 0.3, -1 0.2))",
        "thickness_mm": 100,
        "height_mm": 3000,
        "wall_type_name": "W1"
    }
    
    print("\nCreating wall...")
    wall_res = requests.post(f"{API_BASE}/spatial/walls", json=wall_payload)
    print(f"Status: {wall_res.status_code}")
    
    if wall_res.status_code == 200:
        print(f"✅ Wall created successfully!")
        print(f"Response: {wall_res.json()}")
    else:
        print(f"❌ Wall creation failed!")
        print(f"Response: {wall_res.text}")
else:
    print("❌ Project creation failed!")
