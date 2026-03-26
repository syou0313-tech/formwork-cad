
import requests
import json

API_URL = "http://localhost:8000/api/auth/login"

def verify_auth_endpoint():
    print(f"Testing Endpoint: {API_URL}")
    try:
        # Assuming typical login payload. Adjust if schema differs.
        # But even with bad creds, it should be 401, not 500.
        payload = {"email": "test@example.com", "password": "password"}
        # Adjust header content type if needed (form-data vs json)
        headers = {"Content-Type": "application/x-www-form-urlencoded"} # Fastapi OAuth2PasswordRequestForm usually uses form data
        
        response = requests.post(API_URL, data=payload, headers=headers)
        
        print(f"Status Code: {response.status_code}")
        print(f"Response: {response.text}")
        
    except Exception as e:
        print(f"ERROR: {e}")

if __name__ == "__main__":
    verify_auth_endpoint()
