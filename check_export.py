import sys
import os

# Add src to path
sys.path.insert(0, os.getcwd())

from fastapi.testclient import TestClient
from src.main import app

client = TestClient(app)

def test_export_excel():
    print("Testing Export Excel...")
    payload = {
        "project_title": "Test Project",
        "items": [
            {
                "name": "Wall A",
                "category": "wall",
                "quantity": 100.0,
                "unit": "m2",
                "unit_price": 5000.0,
                "amount": 500000.0,
                "remarks": "Test Remark"
            }
        ]
    }
    
    try:
        response = client.post("/api/export/excel", json=payload)
        print(f"Status Code: {response.status_code}")
        
        if response.status_code != 200:
            print(f"Error: {response.text}")
            return
            
        print(f"Content-Type: {response.headers.get('content-type')}")
        
        if response.content.startswith(b'PK'):
            print("SUCCESS: Excel file received (Magic Bytes PK verified)")
        else:
            print(f"FAILURE: Content does not look like Excel. Start: {response.content[:10]}")
            
    except Exception as e:
        print(f"EXCEPTION: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    test_export_excel()
