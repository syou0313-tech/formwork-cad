import requests
import json
import sys

BASE_URL = "http://localhost:8085/api/erp"

def test_erp_flow():
    print(">>> Testing ERP Flow...")
    
    # 1. Create a Material
    material_data = {
        "code": "M-TEST-002", # Changed to 002 to avoid collision if 001 exists
        "name": "Test Concrete 2",
        "unit": "m3",
        "category": "material",
        "description": "Verification Material"
    }
    
    print(f"Creating item: {material_data['code']}")
    res = requests.post(f"{BASE_URL}/items", json=material_data)
    
    if res.status_code == 400 and "already exists" in res.text:
       print("Item already exists, skipping creation.")
    elif res.status_code != 200:
       print(f"FAIL: Failed to create item: {res.text}")
       sys.exit(1)
    else:
       print("OK: Item created.")

    # 2. List Items
    res = requests.get(f"{BASE_URL}/items?category=material")
    if res.status_code != 200:
        print(f"FAIL: Failed to list items: {res.text}")
        sys.exit(1)
        
    items = res.json()
    found = any(i['code'] == material_data['code'] for i in items)
    
    if found:
        print("OK: Created item found in list.")
    else:
        print("FAIL: Created item NOT found in list.")
        sys.exit(1)

    print("SUCCESS: ERP Flow Verified!")

if __name__ == "__main__":
    test_erp_flow()
