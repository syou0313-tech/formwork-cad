
import requests
import sys

# Since Supabase is running, we can check network connectivity or mock it.
# Actually, the best way to verify without full DB state is to see if the endpoint is reachable
# and returns 404/500 depending on project ID existence, OR 200 if we have a known ID.
# For now, let's just check if import works by causing a code reload.
# But better, let's try to hit the URL.

URL = "http://localhost:8085/api/export/test_project"

print(f"Testing URL: {URL}")

try:
    response = requests.get(URL)
    print(f"Status Code: {response.status_code}")
    # We expect 404 because "test_project" likely doesn't exist, 
    # BUT if we get 500, it might be an internal error (like missing import).
    # If we get ConnectionError, the server is down.
    
    if response.status_code == 404:
        print("Success: Endpoint reached (returned 404 for missing project).")
    elif response.status_code == 200:
        print("Success: Endpoint reached and returned file.")
    else:
        print(f"Failure: Unexpected status code {response.status_code}")
        print(response.text)

except Exception as e:
    print(f"Error: {e}")
