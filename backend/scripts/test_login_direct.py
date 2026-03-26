import requests
import sys

def test_login():
    url = "http://localhost:8001/api/auth/login"
    payload = {
        "email": "admin@example.com",
        "password": "password123"
    }
    try:
        response = requests.post(url, json=payload)
        print(f"Status Code: {response.status_code}")
        if response.status_code == 200:
            print("Login Successful")
            print(response.json())
        else:
            print("Login Failed")
            print(response.text)
    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    test_login()
