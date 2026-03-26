
import urllib.request
import json
import uuid

API_URLS = ["http://localhost:8085", "http://localhost:8000"]

def get_projects(base_url):
    try:
        url = f"{base_url}/api/projects"
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=5) as res:
            if res.status == 200:
                return json.load(res)
    except Exception as e:
        print(f"Warning: Failed to fetch projects from {base_url}: {e}")
    return None

def create_project(base_url):
    url = f"{base_url}/api/projects"
    data = {
        "title": "Default Project",
        "description": "Created via API Seed Script",
        "status": "active"
    }
    json_data = json.dumps(data).encode("utf-8")
    req = urllib.request.Request(url, data=json_data, headers={"Content-Type": "application/json"}, method="POST")
    
    try:
        with urllib.request.urlopen(req, timeout=5) as res:
            if res.status in [200, 201]:
                print(f"✅ Created project at {base_url}")
                return json.load(res)
    except Exception as e:
        print(f"❌ Failed to create project at {base_url}: {e}")
    return None

def main():
    print("=== Seeding Project via API ===")
    
    for base_url in API_URLS:
        print(f"Checking {base_url}...")
        projects = get_projects(base_url)
        
        if projects is not None:
            print(f"Projects found: {len(projects)}")
            if len(projects) == 0:
                print("No projects found. Creating one...")
                create_project(base_url)
            else:
                print("Projects already exist:")
                for p in projects:
                    print(f" - {p.get('title')} ({p.get('id')})")
            return
            
    print("❌ Could not connect to any API to seed project.")

if __name__ == "__main__":
    main()
