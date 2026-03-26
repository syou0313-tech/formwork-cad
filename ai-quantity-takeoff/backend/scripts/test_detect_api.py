
import urllib.request
import json
import sys

def test_detect():
    # Project ID (Mock)
    project_id = "00000000-0000-0000-0000-000000000001"
    url = f"http://localhost:8085/api/slab-steps/detect?project_id={project_id}"
    req = urllib.request.Request(url, method="POST")
    
    print(f"Testing Auto-Detect API: {url}")
    
    try:
        with urllib.request.urlopen(req) as response:
            if response.status == 200:
                data = json.load(response)
                print(f"✅ Auto-Detect Success! Found {len(data)} steps.")
                for step in data:
                    print(f" - ID: {step.get('id')}, Desc: {step.get('description')}, Area: {step.get('side_formwork_area_sqm')} m2")
            else:
                print(f"❌ API returned status: {response.status}")
                print(response.read().decode())
    except urllib.error.URLError as e:
        print(f"❌ Failed to connect to API: {e}")
        # Try port 8000
        try:
             url = f"http://localhost:8000/api/slab-steps/detect?project_id={project_id}"
             req = urllib.request.Request(url, method="POST")
             with urllib.request.urlopen(req) as response:
                 if response.status == 200:
                    data = json.load(response)
                    print(f"✅ Auto-Detect Success (Port 8000)! Found {len(data)} steps.")
        except Exception as e2:
             print(f"❌ Failed on port 8000 too: {e2}")

if __name__ == "__main__":
    test_detect()
