
import requests
import json

def test_login(email, password):
    url = "http://127.0.0.1:8000/api/auth/login"
    payload = {
        "email": email,
        "password": password
    }
    headers = {
        "Content-Type": "application/json"
    }

    print(f"--- Testing Login API ---")
    print(f"URL: {url}")
    print(f"Payload: {json.dumps(payload)}")
    
    try:
        response = requests.post(url, json=payload, headers=headers)
        print(f"Status Code: {response.status_code}")
        print(f"Response Body: {response.text}")
        if response.status_code == 200:
            print("Set-Cookie headers:")
            for cookie in response.cookies:
                print(f"  {cookie.name}: {cookie.value[:10]}...")
    except Exception as e:
        print(f"Error connecting to backend: {e}")

if __name__ == "__main__":
    # Test with both accounts
    test_login("admin@example.com", "password")
    print("\n")
    test_login("demo@example.com", "demo123")
