
import requests

BASE_URL = "http://localhost:8000/api"

def verify_delete_api():
    print("--- 1. Create Dummy Project ---")
    proj = requests.post(f"{BASE_URL}/projects", json={"name": "Delete Test"}).json()
    p_id = proj['id']
    print(f"Created Project ID: {p_id}")
    
    # Check it exists
    check = requests.get(f"{BASE_URL}/projects/{p_id}")
    if check.status_code == 200:
        print("Project exists.")
    else:
        print("Project creation failed.")
        return

    print("--- 2. Delete Project (API) ---")
    del_res = requests.delete(f"{BASE_URL}/projects/{p_id}")
    print(f"Delete Status: {del_res.status_code}")
    
    if del_res.status_code in [200, 204]:
        print("SUCCESS: API Deletion successful.")
    else:
        print(f"FAILURE: API Deletion failed with {del_res.status_code}")
        print(del_res.text)

    # Check it's gone
    check_after = requests.get(f"{BASE_URL}/projects/{p_id}")
    if check_after.status_code == 404:
        print("SUCCESS: Project correctly 404s after delete.")
    else:
        print(f"FAILURE: Project still exists: {check_after.status_code}")

if __name__ == "__main__":
    verify_delete_api()
