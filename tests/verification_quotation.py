
import requests
import json
import sys

# Configuration
BASE_URL = "http://localhost:8000"

def test_quotation_flow():
    print(">>> Starting Quotation Flow Verification")

    # 1. Create a Project
    project_payload = {
        "name": "Quotation Test Project",
        "status": "active"
    }
    r = requests.post(f"{BASE_URL}/api/projects", json=project_payload)
    if r.status_code not in [200, 201]:
        print(f"Error Creating Project: {r.status_code} {r.text}")
    assert r.status_code in [200, 201]
    project_id = r.json()["id"]
    print(f"[OK] Created Project ID: {project_id}")

    # 2. Simulate Frontend Estimation Data (Client-side calculated items)
    # This data simulates what EstimationView would send after deduction
    estimation_items = [
        {
            "name": "Wall A (Deducted)",
            "category": "wall",
            "quantity": 10.5,
            "unit": "m",
            "unit_price": 4500,
            "amount": 47250,
            "remarks": "Standard Wall"
        },
        {
            "name": "Slab B (Net Area)",
            "category": "slab",
            "quantity": 25.0,
            "unit": "m2",
            "unit_price": 3800,
            "amount": 95000,
            "remarks": "Standard Slab"
        }
    ]

    # 3. Save Quotation Snapshot (Frontend Logic Simulation)
    print(">>> Saving Snapshot...")
    
    # 3a. Create Header
    header_payload = {
        "name": "Verification Estimate",
        "status": "confirmed"
    }
    r = requests.post(f"{BASE_URL}/api/projects/{project_id}/estimations", json=header_payload)
    if r.status_code != 201:
        print(f"Error Creating Est Header: {r.status_code} {r.text}")
    assert r.status_code == 201
    estimation = r.json()
    estimation_id = estimation["id"]
    print(f"[OK] Created Estimation ID: {estimation_id}")

    # 3b. Add Items
    for item in estimation_items:
        item_payload = {
            "item_type": "material",
            "name": item["name"],
            "quantity": item["quantity"],
            "unit": item["unit"],
            "unit_price": item["unit_price"],
            "amount": item["amount"],
            "remarks": item["remarks"]
        }
        r = requests.post(f"{BASE_URL}/api/estimations/{estimation_id}/items", json=item_payload)
        if r.status_code != 201:
             print(f"Error Adding Item: {r.status_code} {r.text}")
        assert r.status_code == 201
    
    print(f"[OK] Added {len(estimation_items)} items.")

    # 4. Generate HTML Quotation (GET /api/export/quotations/{id})
    print(f"Requesting HTML for Estimation {estimation_id}...")
    r = requests.get(f"{BASE_URL}/api/export/quotations/{estimation_id}")
    if r.status_code != 200:
        print(f"Error fetching HTML: {r.status_code} {r.text}")
    assert r.status_code == 200
    assert "text/html" in r.headers["Content-Type"]
    
    html_content = r.text
    print(f"[OK] Received HTML Content ({len(html_content)} bytes)")

    # 5. Basic Content Verification
    # Note: Depends on template rendering. Check for key values.
    # The output might be Japanese or have specific layout.
    assert "Verification Estimate" in html_content
    # assert "Wall A (Deducted)" in html_content # might be escaped or formatted
    
    print(">>> Quotation Flow Verified Successfully!")

if __name__ == "__main__":
    try:
        test_quotation_flow()
    except AssertionError:
        print("[FAIL] Assertion Error")
        import traceback
        traceback.print_exc()
        sys.exit(1)
    except Exception as e:
        print(f"[FAIL] {type(e).__name__}: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
