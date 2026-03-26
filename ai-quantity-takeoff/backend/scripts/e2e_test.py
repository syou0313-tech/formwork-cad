
import requests
import json
import sys

# Project ID found in seed script
PROJECT_ID = "00000000-0000-0000-0000-000000000001"
BASE_URL = "http://localhost:8000/api"

def test_full_flow():
    print(f"--- Starting E2E Test for Project {PROJECT_ID} ---")
    
    # 1. Trigger Calculation
    print(f"[1] Triggering Calculation via POST /spatial/calculate/{PROJECT_ID}")
    try:
        calc_response = requests.post(f"{BASE_URL}/spatial/calculate/{PROJECT_ID}")
        calc_response.raise_for_status()
        calc_data = calc_response.json()
        print("    [OK] Calculation successful")
        print(f"    Message: {calc_data.get('message')}")
        print(f"    Total Formwork: {calc_data.get('total_formwork_area_sqm')} m2")
        
        walls_summary = calc_data.get("walls", {})
        print(f"    Walls Total Formwork: {walls_summary.get('total_formwork_area_sqm')} m2")
        print(f"    Walls Deduction: {walls_summary.get('total_deduction_sqm')} m2")
        
        if walls_summary.get("total_deduction_sqm", 0) > 0:
            print("    [PASS] Deduction logic is active (Wall-Column/Beam interference deducted).")
        else:
            print("    [WARNING] Wall deduction is 0. Check interferences.")

    except Exception as e:
        print(f"    [FAIL] Calculation API failed: {e}")
        try:
            print(calc_response.text)
        except:
            pass
        sys.exit(1)

    # 2. Check Detail Deductions
    print(f"\n[2] Fetching Deduction Details via GET /spatial/deductions/{PROJECT_ID}")
    try:
        ded_response = requests.get(f"{BASE_URL}/spatial/deductions/{PROJECT_ID}")
        ded_response.raise_for_status()
        ded_data = ded_response.json()
        
        summary = ded_data.get("summary", {})
        print(f"    Total Deduction Area: {summary.get('total_area_sqm')} m2")
        print(f"    Count by Type: {json.dumps(summary.get('by_type'), indent=2)}")
        
        if summary.get("total_count", 0) > 0:
            print("    [PASS] Deduction details available.")
        else:
             print("    [WARNING] No deduction details found.")

    except Exception as e:
        print(f"    [FAIL] Deduction API failed: {e}")
        sys.exit(1)

    print("\n--- E2E Test Complete ---")

if __name__ == "__main__":
    test_full_flow()
