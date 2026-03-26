
import requests
import sys

# API Base URL
BASE_URL = "http://127.0.0.1:8001/api"
LOGIN_URL = f"{BASE_URL}/auth/login"
PROJECTS_URL = f"{BASE_URL}/projects"

def verify_1k_data():
    session = requests.Session()
    
    # 1. Login
    try:
        print(f"Logging in to {LOGIN_URL}...")
        resp = session.post(LOGIN_URL, json={"email": "admin@example.com", "password": "password123"}, timeout=20)
        resp.raise_for_status()
        print("Login Successful")
    except Exception as e:
        print(f"Login Failed: {e}")
        return

    # 2. Find Project
    try:
        resp = session.get(PROJECTS_URL, timeout=20)
        resp.raise_for_status()
        projects = resp.json()['projects']
        
        for p in projects:
            if p['name'] == "Antigravity Showcase (High Density)":
                target_project = p
                break
        
        if not target_project:
            print("Target Project '1K Mansion Demo (RC 10F)' NOT FOUND!")
            return

        print(f"Found Project: {target_project['name']} (ID: {target_project['id']})")
        
        # 3. Get Project Details (with Floors & Members)
        detail_url = f"{PROJECTS_URL}/{target_project['id']}"
        resp = session.get(detail_url)
        resp.raise_for_status()
        
        project_data = resp.json()
        floors = project_data.get('floors', [])
        
        print(f"Project Loaded. Total Floors: {len(floors)}")
        
        total_members = 0
        for f in floors:
            members = f.get('members', [])
            count = len(members)
            total_members += count
            elevation = f.get('elevation')
            print(f"  - Floor {f['name']}: {count} members (Elev: {elevation}m)")
            
            # Simple check for member types
            types = {}
            for m in members:
                m_type = m.get('type')
                types[m_type] = types.get(m_type, 0) + 1
            print(f"    Types: {types}")

        print(f"Total Members in Project: {total_members}")
        
        if len(floors) == 10 and total_members > 200:
            print("VERIFICATION SUCCESS: 1K Mansion Data seems valid.")
        else:
            print("VERIFICATION WARNING: Data might be incomplete.")

    except Exception as e:
        print(f"API Request Failed: {e}")

if __name__ == "__main__":
    verify_1k_data()
