
import requests

BASE_URL = "http://localhost:8000/api"

def verify_cost_reduction():
    print("--- 1. Setup Data ---")
    # Get a material with stock (From seed or previous test)
    # Using "単管パイプ 4m" again or seeded one.
    materials = requests.get(f"{BASE_URL}/materials").json()
    # Find one with stock (available > 0)
    target = next((m for m in materials if m['available_quantity'] > 10), None)
    
    if not target:
        print("No material with enough stock found. Seeding...")
        requests.post(f"{BASE_URL}/materials/seed")
        materials = requests.get(f"{BASE_URL}/materials").json()
        target = next((m for m in materials if m['available_quantity'] > 10), None)

    print(f"Target Material: {target['name']}, Available: {target['available_quantity']}, Price: {target['unit_price']}")
    
    # Create Project/Est
    proj = requests.post(f"{BASE_URL}/projects", json={"name": "Cost Test"}).json()
    est = requests.post(f"{BASE_URL}/projects/{proj['id']}/estimations", json={"name": "Est 1"}).json()
    
    # Add Item: Qty < Available
    qty1 = 5.0
    print(f"\n--- 2. Add Item (Qty {qty1} < Available) ---")
    item1 = requests.post(f"{BASE_URL}/estimations/{est['id']}/items", json={
        "item_type": "material",
        "name": "Item 1",
        "quantity": qty1,
        "unit": "pcs",
        "unit_price": target['unit_price'],
        "material_id": target['id']
    }).json()
    
    print(f"Item 1 Created. Amount: {item1['amount']}")
    print(f"Stock Allocated: {item1.get('stock_allocated')}, Purchase: {item1.get('purchase_required')}")
    
    if item1['amount'] == 0:
        print("SUCCESS: Amount is 0 because stock covered it.")
    else:
        print(f"FAILURE: Amount should be 0, got {item1['amount']}")

    # Add Item: Qty > Remaining Available
    # Check remaining
    mat_after = requests.get(f"{BASE_URL}/materials/{target['id']}").json()
    remaining = mat_after['available_quantity']
    print(f"Remaining Available: {remaining}")
    
    qty2 = remaining + 10
    print(f"\n--- 3. Add Item (Qty {qty2} > Available {remaining}) ---")
    item2 = requests.post(f"{BASE_URL}/estimations/{est['id']}/items", json={
        "item_type": "material",
        "name": "Item 2",
        "quantity": qty2,
        "unit": "pcs",
        "unit_price": target['unit_price'],
        "material_id": target['id']
    }).json()
    
    print(f"Item 2 Created. Amount: {item2['amount']}")
    print(f"Stock Allocated: {item2['stock_allocated']}, Purchase: {item2['purchase_required']}")
    
    expected_purchase = 10
    expected_amount = 10 * target['unit_price']
    
    if item2['stock_allocated'] == remaining and item2['purchase_required'] == 10:
         print("SUCCESS: Allocation logic correct.")
    else:
         print("FAILURE: Allocation logic incorrect.")
         
    if item2['amount'] == expected_amount:
         print("SUCCESS: Amount calculation correct.")
    else:
         print(f"FAILURE: Expected amount {expected_amount}, got {item2['amount']}")

if __name__ == "__main__":
    verify_cost_reduction()
