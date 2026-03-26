"""
Trigger calculation for all projects via API
"""
import requests
import time

# Login
s = requests.Session()
login = s.post('http://localhost:8000/api/auth/login', 
               json={'email': 'admin@example.com', 'password': 'password'})
print('Login status:', login.status_code)

# Get projects
projects = s.get('http://localhost:8000/api/projects')
if not projects.ok:
    print('Failed to get projects:', projects.status_code)
    exit(1)

data = projects.json()
project_list = data.get('projects', data) if isinstance(data, dict) else data

print(f'Found {len(project_list)} projects')

for p in project_list:
    pid = p['id']
    name = p['name']
    print(f'\nProcessing: {name[:40]}... ({pid})')
    
    # Trigger calculation via spatial-calc endpoint
    calc = s.post(f'http://localhost:8000/api/spatial-calc/calculate/quantities',
                  params={'project_id': pid})
    if calc.ok:
        print(f'  Started calculation: {calc.json()}')
    else:
        # Try alternative endpoint
        calc = s.post(f'http://localhost:8000/api/calculation/projects/{pid}/recalculate')
        if calc.ok:
            print(f'  Started calculation (alt): {calc.json()}')
        else:
            print(f'  Failed: {calc.status_code} - {calc.text[:200]}')
    
    # Wait a bit between requests
    time.sleep(1)
