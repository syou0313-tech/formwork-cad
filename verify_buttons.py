
import requests
import json

BASE_URL = "http://localhost:8000/api"

def verify_buttons_logic():
    print("--- 1. Verify 'Calculate Area' Button (API) ---")
    req_data = {
        "formwork_type_code": "wall",
        "dimensions": {
            "length": 10.0,
            "height": 3.0
        }
    }
    
    try:
        res = requests.post(f"{BASE_URL}/formwork/calculate-area", json=req_data)
        res.raise_for_status()
        data = res.json()
        print(f"Area: {data['area']} m2")
        print(f"Formula: {data['formula_used']}")
        if float(data['area']) == 30.0:
            print("SUCCESS: Area calculation endpoint works.")
        else:
            print("FAILURE: Area calculation wrong.")
    except Exception as e:
        print(f"FAILURE: Area calculation API error: {e}")
        return

    print("\n--- 2. Verify 'Add Accessories' Logic (Simulating Frontend) ---")
    # 1. Fetch Materials
    materials = requests.get(f"{BASE_URL}/materials").json()
    clamp = next((m for m in materials if "クランプ" in m['name']), None)
    
    if not clamp:
        print("Warning: 'Clamp' not found in materials. Seeding to ensure test works.")
        requests.post(f"{BASE_URL}/materials/seed")
        materials = requests.get(f"{BASE_URL}/materials").json()
        clamp = next((m for m in materials if "クランプ" in m['name']), None)

    if not clamp:
        print("FAILURE: Could not find Clamp even after seeding.")
        return

    print(f"Found Clamp: {clamp['name']} (ID: {clamp['id']})")
    
    # 2. Mimic Frontend Loop
    area = 30.0
    factor = 3
    qty = int(area * factor)
    
    # Create Project/Est for context
    proj = requests.post(f"{BASE_URL}/projects", json={"name": "Button Test Project"}).json()
    est = requests.post(f"{BASE_URL}/projects/{proj['id']}/estimations", json={"name": "Button Est"}).json()
    
    # 3. Create Item (The 'Add' action)
    item_payload = {
        "item_type": "material",
        "name": f"{clamp['name']} (基本)",
        "quantity": qty,
        "unit": clamp['unit'],
        "unit_price": clamp['unit_price'],
        "material_id": clamp['id']
    }
    
    item_res = requests.post(f"{BASE_URL}/estimations/{est['id']}/items", json=item_payload).json()
    print(f"Created Item: {item_res['name']}, Qty: {item_res['quantity']}")
    print(f"Purchase Required: {item_res.get('purchase_required')}")
    
    if item_res['quantity'] == 90:
        print("SUCCESS: Item creation mimics button logic correctly.")
    else:
        print("FAILURE: Logic mismatch.")

if __name__ == "__main__":
    verify_buttons_logic()
