import requests
import json
import sys

try:
    url = "http://localhost:8085/api/projects/"
    payload = {
        "name": "Validation Project",
        "description": "Created via verification script"
    }
    headers = {
        "Content-Type": "application/json"
    }

    print(f"Sending POST request to {url}")
    try:
        response = requests.post(url, json=payload, headers=headers, timeout=5)
    except requests.exceptions.Timeout:
        print("❌ FAILURE: Request timed out")
        sys.exit(1)

    print(f"Status Code: {response.status_code}")
    print(f"Response: {response.text}")

    if response.status_code in [200, 201]:
        print("✅ SUCCESS: Project created")
        sys.exit(0)
    else:
        print("❌ FAILURE: Could not create project")
        sys.exit(1)

except Exception as e:
    print(f"❌ EXCEPTION: {str(e)}")
    sys.exit(1)
