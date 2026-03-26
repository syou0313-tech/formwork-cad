
import urllib.request
import json
import sys

def trigger_seed():
    url = "http://localhost:8085/api/slab-steps/debug/seed"
    req = urllib.request.Request(url, method="POST")
    
    try:
        with urllib.request.urlopen(req) as response:
            if response.status == 200:
                data = json.load(response)
                print("✅ Successfully seeded via API!")
                print(json.dumps(data, indent=2))
            else:
                print(f"❌ API returned status: {response.status}")
                print(response.read().decode())
    except urllib.error.URLError as e:
        print(f"❌ Failed to connect to API: {e}")
        # Try port 8000 just in case
        print("Retrying on port 8000...")
        try:
            url = "http://localhost:8000/api/slab-steps/debug/seed"
            req = urllib.request.Request(url, method="POST")
            with urllib.request.urlopen(req) as response:
                if response.status == 200:
                    data = json.load(response)
                    print("✅ Successfully seeded via API (Port 8000)!")
                    print(json.dumps(data, indent=2))
        except Exception as e2:
             print(f"❌ Failed on port 8000 too: {e2}")

if __name__ == "__main__":
    trigger_seed()
