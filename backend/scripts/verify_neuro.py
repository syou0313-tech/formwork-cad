
import requests
import json
import uuid

API_URL = "http://localhost:8000/api/analysis/neuro-symbolic/calculate"

def verify_neuro_endpoint():
    print(f"Testing Endpoint: {API_URL}")
    
    # Random Project ID (Endpoint doesn't validate existence in prototype mode yet)
    project_id = str(uuid.uuid4())
    
    payload = {
        "project_id": project_id,
        "instructions": "Extract columns specifically."
    }
    
    try:
        response = requests.post(API_URL, json=payload)
        print(f"Status Code: {response.status_code}")
        
        if response.status_code == 200:
            data = response.json()
            print("Response Data:")
            print(json.dumps(data, indent=2, ensure_ascii=False))
            
            if data.get("status") == "success":
                mode = data.get("mode")
                print(f"SUCCESS: Endpoint returned success in '{mode}' mode.")
                return True
            else:
                print("FAILURE: Response status is not success.")
                return False
        else:
            print(f"FAILURE: Unexpected status code. {response.text}")
            return False
            
    except Exception as e:
        print(f"ERROR: {e}")
        return False

if __name__ == "__main__":
    verify_neuro_endpoint()
