import requests
import json

# 1. Login to get cookies
login_url = "http://127.0.0.1:8000/api/auth/login"
projects_url = "http://127.0.0.1:8000/api/projects"

session = requests.Session()

# Login
login_resp = session.post(login_url, json={
    "email": "admin@example.com",
    "password": "admin123"
})

print(f"Login Status: {login_resp.status_code}")
print(f"Login Response: {login_resp.text[:200]}")
print(f"Cookies: {session.cookies.get_dict()}")

# Get Projects
projects_resp = session.get(projects_url)
print(f"\nProjects Status: {projects_resp.status_code}")
print(f"Projects Response (full): {projects_resp.text}")
