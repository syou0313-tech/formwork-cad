import requests
import json
import sys
from uuid import UUID

def main():
    base_url = "http://localhost:8000/api"
    session = requests.Session()

    # 0. Login
    print("Logging in...")
    try:
        login_resp = session.post(f"{base_url}/auth/login", json={
            "email": "test@example.com",
            "password": "password"
        })
        login_resp.raise_for_status()
        print("Login success.")
    except Exception as e:
        print(f"Login failed: {e}")
        # Try to print response text for debugging
        if 'login_resp' in locals():
            print(login_resp.text)
        return
    
    # 1. Get Projects
    print("Fetching projects...")
    try:
        resp = session.get(f"{base_url}/projects")
        resp.raise_for_status()
        data = resp.json()
        # The API definition says /projects returns {projects: [...] ...} OR List[ProjectResponse]?
        # Let's check keys.
        if isinstance(data, dict) and "projects" in data:
            projects = data["projects"]
        elif isinstance(data, list):
            projects = data
        else:
             projects = [] # fallback
    except Exception as e:
        print(f"Failed to fetch projects: {e}")
        return

    if not projects:
        print("No projects found.")
        return

    target_project = projects[0]
    project_id = target_project["id"]
    print(f"Target Project: {target_project['name']} ({project_id})")

    # 2. Get Floors for Project
    try:
        resp = session.get(f"{base_url}/projects/{project_id}")
        resp.raise_for_status()
        project_detail = resp.json()
        floors = project_detail.get("floors", [])
    except Exception as e:
        print(f"Failed to fetch project detail: {e}")
        return

    if not floors:
        print("No floors found.")
        return

    target_floor = floors[0]
    floor_id = target_floor["id"]
    print(f"Target Floor: {target_floor['name']} ({floor_id})")

    # 3. Fetch Members
    print(f"Fetching members for floor {floor_id}...")
    try:
        resp = session.get(f"{base_url}/floors/{floor_id}/members")
        resp.raise_for_status()
        data = resp.json()
        members = data.get("members", [])
    except Exception as e:
        print(f"Failed to fetch members: {e}")
        return

    print(f"Found {len(members)} members.")
    
    # 4. Check Geometry field
    wkt_count = 0
    none_count = 0
    
    for m in members:
        geo = m.get("geometry")
        if geo:
            wkt_count += 1
            if wkt_count <= 3:
                print(f"[DEBUG] Member {m['type']} {m['name']} Geometry: {geo[:50]}...")
        else:
            none_count += 1
            if none_count <= 3:
               print(f"[WARN] Member {m['type']} {m['name']} has NO geometry (None)")

    print(f"\nSummary:")
    print(f"Total Members: {len(members)}")
    print(f"With WKT Geometry: {wkt_count}")
    print(f"Without Geometry: {none_count}")
    
    if none_count > 0:
        print("FAILURE: Some members are missing geometry data.")
    else:
        print("SUCCESS: All members have geometry data.")

if __name__ == "__main__":
    main()
