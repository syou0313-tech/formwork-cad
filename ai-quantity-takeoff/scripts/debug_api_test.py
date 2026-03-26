import requests
import json

API_BASE = "http://localhost:8085/api"

# 1. Create Project
print("Creating project...")
project_res = requests.post(f"{API_BASE}/projects/", json={
    "name": "Debug Test Project",
    "description": "Testing column creation"
})
print(f"Project creation: {project_res.status_code}")
if project_res.status_code == 200:
    project_id = project_res.json()["id"]
    print(f"Project ID: {project_id}")
else:
    print(f"Error: {project_res.text}")
    exit(1)

# 2. Create Column
print("\nCreating column...")
col_payload = {
    "project_id": project_id,
    "geometry": "POLYGON((0 0, 0.5 0, 0.5 0.5, 0 0.5, 0 0))",
    "width_mm": 500,
    "depth_mm": 500,
    "height_mm": 3000,
    "column_type_name": "C1"
}

print(f"Payload: {json.dumps(col_payload, indent=2)}")

col_res = requests.post(f"{API_BASE}/spatial/columns", json=col_payload)
print(f"\nColumn creation: {col_res.status_code}")
print(f"Response: {col_res.text}")

if col_res.status_code == 200:
    print("\n✅ SUCCESS!")
else:
    print("\n❌ FAILED!")
