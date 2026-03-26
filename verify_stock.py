
import requests
import json

BASE_URL = "http://localhost:8000/api"

def verify_stock_logic():
    print("--- 1. Get Material Info (Before) ---")
    materials = requests.get(f"{BASE_URL}/materials").json()
    target_material = next((m for m in materials if m['name'].startswith("単管パイプ 4m")), None)
    
    if not target_material:
        print("Error: Target material not found. Please seed data first.")
        return

    m_id = target_material['id']
    initial_reserved = target_material.get('reserved_quantity', 0)
    initial_stock = target_material.get('stock_quantity', 0)
    print(f"Target: {target_material['name']} (ID: {m_id})")
    print(f"Current Stock: {initial_stock}, Reserved: {initial_reserved}")

    print("\n--- 2. Create Project & Estimation Item ---")
    # Create Project
    proj = requests.post(f"{BASE_URL}/projects", json={
        "name": "Inventory Test Project",
        "description": "To test reservation logic"
    }).json()
    p_id = proj['id']
    print(f"Created Project ID: {p_id}")

    # Create Estimation
    est = requests.post(f"{BASE_URL}/projects/{p_id}/estimations", json={"name": "Test Est"}).json()
    e_id = est['id']
    
    # Create Item linked to material
    item_qty = 50
    requests.post(f"{BASE_URL}/estimations/{e_id}/items", json={
        "item_type": "material",
        "name": "Pipe Usage",
        "quantity": item_qty,
        "unit": "本",
        "unit_price": 1000,
        "material_id": m_id
    })
    print(f"Created Estimation Item with Quantity: {item_qty}")

    print("\n--- 3. Verify Material Info (After) ---")
    # Fetch specific material detail
    m_after = requests.get(f"{BASE_URL}/materials/{m_id}").json()
    new_reserved = m_after.get('reserved_quantity', 0)
    new_available = m_after.get('available_quantity', 0)
    
    print(f"New Reserved: {new_reserved}")
    print(f"New Available: {new_available}")
    
    expected_reserved = initial_reserved + item_qty
    if new_reserved == expected_reserved:
        print(f"SUCCESS: Reserved quantity increased by {item_qty}.")
    else:
        print(f"FAILURE: Expected reserved {expected_reserved}, got {new_reserved}")
        
    if new_available == (initial_stock - new_reserved):
        print("SUCCESS: Available quantity is correct.")
    else:
         print(f"FAILURE: Available quantity calc error.")

if __name__ == "__main__":
    verify_stock_logic()
