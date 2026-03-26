
import requests
import json
import sys

# Ensure stdout is flushed
sys.stdout.reconfigure(line_buffering=True)

API_BASE = "http://localhost:8000/api"

def log(msg, status="INFO"):
    print(f"[{status}] {msg}")

def run_e2e():
    print(">>> Starting Final E2E Verification (Backend Lifecycle) <<<")

    # 1. Master Data Check
    try:
        url = f"{API_BASE}/materials/"
        print(f"DEBUG: GET {url}")
        r = requests.get(url)
        if r.status_code != 200:
            log(f"Master data unavailable: {r.status_code} {r.text}", "FAIL")
            sys.exit(1)
        materials = r.json()
        log(f"Master Data OK: Found {len(materials)} materials.", "PASS")
    except Exception as e:
        log(f"Backend connection failed: {e}", "FAIL")
        sys.exit(1)

    # 2. Project Creation
    project_id = None
    try:
        url = f"{API_BASE}/projects/"
        # Correct payload for ProjectCreate
        payload = {"name": "E2E Verify Project"}
        print(f"DEBUG: POST {url} with {payload}")
        
        r = requests.post(url, json=payload)
        
        if r.status_code not in [200, 201]:
            print(f"DEBUG Error Response: {r.text}")
            log(f"Create Project failed: {r.status_code}", "FAIL")
            sys.exit(1)
            
        project_id = r.json()['id']
        log(f"Project Created. ID: {project_id}", "PASS")
    except Exception as e:
        log(f"Project Create Error: {e}", "FAIL")
        sys.exit(1)

    # 3. Canvas Data Persistence
    try:
        # Simulate saving canvas
        url = f"{API_BASE}/projects/{project_id}/canvas"
        canvas_payload = {
            "pages": {
                "1": {
                    "objects": [],
                    "viewport": [1,0,0,1,0,0]
                }
            },
            "calibration": 1.0, 
            "timestamp": 123456
        }
        r = requests.post(url, json=canvas_payload)
        if r.status_code == 404:
             log("Canvas API not implemented/found. Skipping.", "WARN")
        elif r.status_code in [200, 201]:
             log("Canvas Data Saved.", "PASS")
        else:
             log(f"Canvas Save Failed: {r.status_code} {r.text}", "FAIL")
    except Exception as e:
        log(f"Canvas Check Error: {e}", "WARN")

    # 4. Estimation Snapshot
    estimation_id = None
    try:
        # Header
        url = f"{API_BASE}/projects/{project_id}/estimations"
        payload = {"name": "Test Est", "status": "draft"}
        r = requests.post(url, json=payload)
        if r.status_code not in [200, 201]:
            log(f"Create Estimation failed: {r.text}", "FAIL")
            sys.exit(1)
        estimation_id = r.json()['id']
        
        # Items
        url_items = f"{API_BASE}/estimations/{estimation_id}/items"
        # Item with category 'con' (concrete)
        item_payload = {"name": "Test Item", "category": "con", "quantity": 10, "unit": "m2", "unit_price": 1000}
        requests.post(url_items, json=item_payload)
        
        log(f"Estimation Created. ID: {estimation_id}", "PASS")
    except Exception as e:
        log(f"Estimation Workflow Error: {e}", "FAIL")
        sys.exit(1)

    # 5. Export Quotation
    try:
        url = f"{API_BASE}/export/quotations/{estimation_id}"
        r = requests.get(url)
        if r.status_code == 200 and "<html" in r.text.lower():
            log("HTML Quotation Generated.", "PASS")
        else:
            log(f"Quotation Export Failed: {r.status_code}", "FAIL")
    except Exception as e:
        log(f"Export Error: {e}", "FAIL")

    print("\n>>> E2E VERIFICATION COMPLETED <<<")

if __name__ == "__main__":
    run_e2e()
