import requests
import sys

base_url = "http://localhost:8000"
s = requests.Session()

try:
    # Login
    print("Logging in...")
    resp = s.post(f"{base_url}/api/auth/login", json={"email": "demo@example.com", "password": "demo123"})
    print(f"Login Status: {resp.status_code}")
    if resp.status_code != 200:
        print(f"Login Failed: {resp.text}")
        sys.exit(1)

    # Get Projects
    print("Fetching Projects...")
    resp = s.get(f"{base_url}/api/projects")
    print(f"Projects Status: {resp.status_code}")
    data = resp.json()
    print(f"Projects JSON: {data}")
    if not data.get("projects"):
        print("No projects found.")
        sys.exit(1)
    
    project_id = data["projects"][0]["id"]
    print(f"Target Project ID: {project_id}")

    # Get Project Detail to get Floor ID
    print("Fetching Project Details...")
    resp = s.get(f"{base_url}/api/projects/{project_id}")
    print(f"Project Detail Status: {resp.status_code}")
    if resp.status_code != 200:
        print(f"Failed to get project detail: {resp.text}")
        sys.exit(1)
    
    project_detail = resp.json()
    if not project_detail.get("floors"):
        print("No floors found.")
        sys.exit(1)
        
    floor_id = project_detail["floors"][0]["id"]
    print(f"Target Floor ID: {floor_id}")

    # Get Members (Trigger 500)
    print("Fetching Members...")
    resp = s.get(f"{base_url}/api/floors/{floor_id}/members")
    print(f"Members Status: {resp.status_code}")
    print(f"Response Body: {resp.text[:1000]}")

except Exception as e:
    print(f"An error occurred: {e}")
