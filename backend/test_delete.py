import requests

s = requests.Session()
login = s.post('http://localhost:8000/api/auth/login', json={'email': 'admin@example.com', 'password': 'password'})
print('Login:', login.status_code)

projects = s.get('http://localhost:8000/api/projects')
print('Projects:', projects.status_code)
if projects.status_code == 200:
    data = projects.json()
    if data.get('projects'):
        first = data['projects'][0]
        project_id = first['id']
        print(f"Deleting: {first['name']} ({project_id})")
        delete = s.delete(f'http://localhost:8000/api/projects/{project_id}')
        print(f'Delete status: {delete.status_code}')
        print(f'Delete response: {delete.text[:500] if delete.text else "empty"}')
