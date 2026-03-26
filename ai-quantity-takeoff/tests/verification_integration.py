import sys
import os
import uuid
import json
from dotenv import load_dotenv

# Load env vars
load_dotenv(os.path.join(os.getcwd(), '.env'))
sys.path.append(os.path.join(os.getcwd(), 'backend'))

from app.services.cost_engine import cost_engine
from app.db.models import EstimationItemCreate

def test_integration_logic():
    print(">>> Testing Integration: Analysis -> Cost Engine -> Breakdown -> Batch Save Structure")

    # 1. Mock Analysis Result
    mock_quantities = [
        {"id": "room_1", "name": "Living Room Wall", "category": "living", "area_m2": 20.0}
    ]
    
    # 2. Run Cost Engine
    enriched = cost_engine.enrich_quantities(mock_quantities)
    item = enriched[0]
    info = item.get('cost_info')
    
    print(f"Enriched: {item['name']} -> JPY {info['total_cost']} (Breakdown len: {len(info['breakdown'])})")
    
    # 3. Simulate Frontend "Result -> Batch Structure" conversion
    project_id = uuid.uuid4()
    batch_items = []
    
    # Parent Item
    parent_id = uuid.uuid4()
    parent_item = {
        "id": parent_id,
        "project_id": project_id,
        "name": item['name'],
        "unit": "m2",
        "quantity": item['area_m2'],
        "unit_price": info['unit_price'],
        "is_compound": True,
        "code": info['item_code']
    }
    batch_items.append(parent_item)
    
    # Children Items (Breakdown)
    for b in info['breakdown']:
        child_id = uuid.uuid4()
        child = {
            "id": child_id,
            "project_id": project_id,
            "parent_id": parent_id,
            "name": b['name'],
            "unit": "m2", # Logic simplification
            "quantity": b['quantity'] * item['area_m2'], # Total Qty = Parent Qty * Unit Qty
            "unit_price": b['unit_price'],
            "is_compound": False,
            "code": "CHILD-CODE" # Mock
        }
        batch_items.append(child)
        
    print(f"Generated Batch Payload: {len(batch_items)} items")
    
    # 4. Verify Payload Structure (Mocking API call)
    # We just check if Pydantic accepts it
    try:
        valid_models = [EstimationItemCreate(**i) for i in batch_items]
        print("PASS: Payload matches EstimationItemCreate schema.")
        for m in valid_models:
            print(f"  - {m.name} (Parent: {m.parent_id})")
    except Exception as e:
        print(f"FAIL: Schema validation failed: {e}")
        sys.exit(1)

    print("SUCCESS: Integration Logic (Data Flow) Verified.")

if __name__ == "__main__":
    test_integration_logic()
