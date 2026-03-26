import requests
import json

def verify():
    # Get latest project
    projects = requests.get('http://localhost:8000/api/projects').json().get('projects', [])
    if not projects:
        print("No projects found")
        return
        
    latest_project = projects[0] # Sorted DESC by default
    pid = latest_project['id']
    print(f"Checking Project: {pid}")
    
    # Get 1F members
    p_detail = requests.get(f'http://localhost:8000/api/projects/{pid}').json()
    fid = p_detail['floors'][0]['id']
    
    members = requests.get(f'http://localhost:8000/api/floors/{fid}/members').json().get('members', [])
    
    # Check B3
    targets = [m for m in members if 'B3' in m['name'] or 'G1' in m['name']]
    for t in targets:
        print(f"{t['name']} ({t['type']}): W={t['width']}, D={t['depth']}, H={t['height']}")
        
        # Validation Logic
        # B3 originally: W=0.3, D=0.6, H=5.0 (Standing)
        # Fixed: W=5.0 or D=5.0 (Laying down)
        if t['width'] > 2.0 or t['depth'] > 2.0:
             print("  -> OK (Rotated)")
        else:
             print("  -> FAIL (Still standing)")

if __name__ == "__main__":
    verify()
