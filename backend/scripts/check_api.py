
import requests
import sys

# Project ID (from previous step check)
PROJECT_ID = "fe5d1863-a884-4ddf-b210-bafb04feb7a8"
BASE_URL = "http://127.0.0.1:8001/api/projects"

# Auth (Need token? Ideally yes, but let's try to simulate or use a script that bypasses auth if possible, 
# or use the login endpoint first.)

# Ideally I should use the internal DB session logic to simulate the API response logic 
# OR just hit the API if I can get a token.
# Let's try to use the `test_client` approach or just standard requests if I can login.
# For simplicity, since I have direct code access, I might just debug the code logic,
# BUT the user is running the server. So hitting the real server is best.
# I need to login first.

def check_api():
    session = requests.Session()
    
    # 1. Login
    login_url = "http://127.0.0.1:8001/api/auth/login"
    try:
        resp = session.post(login_url, json={"email": "admin@example.com", "password": "password123"})
        resp.raise_for_status()
        # Cookie is set automatically in session
        # But we might need CSRF if implemented? No, just HttpOnly cookies.
        # Wait, the response sets cookies, requests session handles them.
        # Do we need headers? "Authorization: Bearer" is NOT used here, cookies are used.
        # But wait, create_access_token returns a token, maybe we can use it?
        # The login response does NOT return the token in body, only in cookie.
        # So we just rely on session cookies.
        print("Login Successful")
    except Exception as e:
        print(f"Login Failed: {e}")
        # print body for debug
        try:
             print(resp.text)
        except:
             pass
        return

    # 2. Get Project
    project_url = f"{BASE_URL}/{PROJECT_ID}"
    try:
        print(f"Fetching Project: {project_url}")
        # Only cookies needed
        resp = session.get(project_url)
        if resp.status_code != 200:
            print(f"Error: {resp.status_code} - {resp.text}")
            return
        
        data = resp.json()
        print(f"Project Name: {data.get('name')}")
        
        floors = data.get('floors', [])
        print(f"Floors Count: {len(floors)}")
        
        for f in floors:
            members = f.get('members', [])
            print(f"  Floor {f['name']} (ID: {f['id']}): {len(members)} members")
            if members:
                print(f"    First Member: {members[0]['name']} ({members[0]['type']}) z={members[0]['pos_z']}")
            else:
                print("    NO MEMBERS IN RESPONSE!")
                
    except Exception as e:
        print(f"Request Failed: {e}")

if __name__ == "__main__":
    check_api()
