
import requests
import json

BASE_URL = "http://localhost:8000/api/projects"
TARGET_ID = "bb7031a1-4adb-4b64-aa8f-f24f162d596b"


session = requests.Session()
LOGIN_URL = "http://localhost:8000/api/auth/login"

def debug_project():
    # Login first
    print("--- Logging in ---")
    try:
        payload = {"email": "test@example.com", "password": "password"} 
        headers = {"Content-Type": "application/json"}
        # Use json parameter for automatic serialization and content-type
        res = session.post(LOGIN_URL, json=payload)
        if res.status_code != 200:
            print(f"Login Failed: {res.status_code} {res.text}")
            return
        print("Login Success")
    except Exception as e:
        print(f"Login Exception: {e}")
        return

    print("--- Listing Projects ---")
    try:
        res = session.get(BASE_URL)
        print(f"List Status: {res.status_code}")
        if res.status_code == 200:
            projects = res.json()
            # print(res.text[:500])
            print("Project List: OK")
        else:
            print(f"List Error: {res.text}")
    except Exception as e:
        print(f"List Exception: {e}")

    print(f"\n--- Getting Target Project {TARGET_ID} ---")
    try:
        res = session.get(f"{BASE_URL}/{TARGET_ID}")
        print(f"Get Status: {res.status_code}")
        print(f"Response: {res.text}")
    except Exception as e:
        print(f"Get Exception: {e}")

if __name__ == "__main__":
    debug_project()

