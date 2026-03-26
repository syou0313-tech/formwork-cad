from fastapi.testclient import TestClient
from app.main import app
import os
from dotenv import load_dotenv

# Load env for Supabase connection (TestClient runs in same process)
load_dotenv(dotenv_path='.env')

client = TestClient(app)

def test_api_flow():
    print("🚀 Testing API with Supabase Backend...")
    
    payload = {
        "data": {
            "version": "5.3.0",
            "objects": [{"type": "rect", "width": 100, "height": 100}]
        }
    }
    
    # 1. Save Data
    print("Testing POST /projects/default-project/cad-data ...")
    response = client.post("/projects/default-project/cad-data", json=payload)
    if response.status_code != 200:
        print(f"❌ Failed to save: {response.text}")
        exit(1)
    
    print(f"✅ Save Response: {response.json()}")
    
    # 2. Load Data
    print("Testing GET /projects/default-project/cad-data ...")
    response_get = client.get("/projects/default-project/cad-data")
    if response_get.status_code != 200:
        print(f"❌ Failed to load: {response_get.text}")
        exit(1)
        
    loaded_data = response_get.json()
    print(f"✅ Load Response: {loaded_data}")
    
    # Verify Content
    if loaded_data['data']['objects'][0]['type'] == 'rect':
        print("✅ Data Integrity Verified!")
    else:
        print("❌ Data Mismatch")
        exit(1)

if __name__ == "__main__":
    test_api_flow()
