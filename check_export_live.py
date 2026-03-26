import requests
import sys

def test_live():
    url = "http://127.0.0.1:8000/api/export/excel"
    payload = {
        "project_title": "Live Test Project",
        "items": [
            {
                "name": "Live Wall",
                "category": "wall",
                "quantity": 123.45,
                "unit": "m2",
                "unit_price": 4500.0,
                "amount": 555525.0,
                "remarks": "Generated Live"
            }
        ]
    }
    
    try:
        print(f"POST {url}")
        response = requests.post(url, json=payload)
        print(f"Status: {response.status_code}")
        
        if response.status_code == 200:
            print("Success! Got 200 OK")
            print(f"Content-Type: {response.headers.get('Content-Type')}")
            if response.content.startswith(b'PK'):
                print("Magic bytes PK found. Valid Excel.")
                with open("test_export_result.xlsx", "wb") as f:
                    f.write(response.content)
                print("Saved to test_export_result.xlsx")
            else:
                print("Invalid content.")
        else:
            print(f"Failed. {response.text}")
            
    except Exception as e:
        print(f"Connection failed: {e}")

if __name__ == "__main__":
    test_live()
