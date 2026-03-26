import requests
import json

# Login
s = requests.Session()
login = s.post('http://localhost:8000/api/auth/login', json={'email': 'admin@example.com', 'password': 'password'})
print('Login status:', login.status_code)

# Get specific project with floors and members
project_id = "25c29fd4-ece6-471d-a8ac-565264f20861"
project = s.get(f'http://localhost:8000/api/projects/{project_id}')
print(f'Project {project_id} status:', project.status_code)
if project.ok:
    data = project.json()
    print(f'Project name: {data.get("name")}')
    floors = data.get('floors', [])
    print(f'Floors: {len(floors)}')
    for f in floors:
        members = f.get('members', [])
        print(f'  Floor {f["name"]}: {len(members)} members')
        if members:
            for m in members[:3]:
                print(f'    - {m["type"]}: pos=({m.get("pos_x")}, {m.get("pos_y")}), geometry={m.get("geometry", "")[:50] if m.get("geometry") else "None"}...')
