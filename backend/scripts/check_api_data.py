
import requests
import json
import sys

BASE_URL = "http://localhost:8000/api"
EMAIL = "admin@example.com"
PASSWORD = "password123"

def main():
    print(f"Logging in as {EMAIL}...")
    s = requests.Session()
    try:
        resp = s.post(f"{BASE_URL}/auth/login", json={"email": EMAIL, "password": PASSWORD})
        resp.raise_for_status()
    except Exception as e:
        print(f"Login request failed: {e}")
        return

    print("Login Response Body:")
    print(resp.text)
    
    data = resp.json()
    if "access_token" in data:
        token = data["access_token"]
        s.headers.update({"Authorization": f"Bearer {token}"})
        print("Token found in body.")
    else:
        print("No access_token in body. Checking cookies...")
        if s.cookies:
            print(f"Cookies found: {s.cookies.get_dict()}")
        else:
            print("No cookies found! Auth mechanism unclear.")

    print("Fetching projects...")
    # Note: URL does not have trailing slash due to recent fix
    resp = s.get(f"{BASE_URL}/projects")
    if resp.status_code != 200:
        print(f"Failed to get projects: {resp.status_code} {resp.text}")
        return
    
    data = resp.json()
    projects = data.get("projects", [])
    if not projects:
        print("No projects found.")
        return
    
    # Sort by created_at desc just in case
    # projects.sort(key=lambda x: x['created_at'], reverse=True)
    latest_project = projects[0]
    pid = latest_project["id"]
    print(f"Latest Project: {latest_project['name']} ({pid})")
    
    print(f"Fetching project details (floors) for {pid}...")
    resp = s.get(f"{BASE_URL}/projects/{pid}")
    if resp.status_code != 200:
        print(f"Failed: {resp.status_code} {resp.text}")
        return
        
    p_detail = resp.json()
    floors = p_detail.get("floors", [])
    if not floors:
        print("No floors found.")
        return
    
    floor = floors[0]
    fid = floor["id"]
    print(f"Target Floor: {floor['name']} ({fid})")
    
    print(f"Fetching members for floor {fid}...")
    resp = s.get(f"{BASE_URL}/floors/{fid}/members")
    if resp.status_code != 200:
        print(f"Failed: {resp.status_code} {resp.text}")
        return
    
    members_data = resp.json()
    members = members_data.get("members", [])
    print(f"Members found: {len(members)}")
    if members:
        print("First member data:")
        print(json.dumps(members[0], indent=2))
    else:
        print("MEMBER LIST IS EMPTY!")

if __name__ == "__main__":
    main()
