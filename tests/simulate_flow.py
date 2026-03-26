import requests
import json
import os

BASE_URL = "http://localhost:8000"

def test_flow():
    print("=== STARTING FLOW SIMULATION ===")
    
    # 1. Simulate PDF Analysis
    print("\n1. Uploading PDF to /api/analyze-pdf...")
    pdf_path = "import_data/新栄1丁目　構造図.pdf"
    
    if not os.path.exists(pdf_path):
        print(f"Error: File {pdf_path} not found.")
        return

    # Note: verify end point. It is likely just /api/analyze-pdf or /analyze-pdf depending on router prefix.
    # checking main.py might be needed, but usually it is /api/v1/... or just /...
    # Let's try /analyze-pdf based on previous view of pdf_analysis.py which had @router.post("/analyze-pdf")
    # and main.py likely includes it.
    
    url = f"{BASE_URL}/api/analyze-pdf"
    files = {'files': open(pdf_path, 'rb')}
    
    try:
        response = requests.post(url, files=files)
        if response.status_code != 200:
            print(f"Analysis Failed: {response.status_code} - {response.text}")
            # If backend is running with mock/simulation, it might work without OpenAI key.
            # If it fails due to missing key, that is also a "Stop".
            return
            
        result = response.json()
        print("Analysis Success! Result keys:", result.keys())
        
        # 2. Check for "Next Step"
        # Is there any field in result that creates a Project ID?
        if 'project_id' in result:
            print(f"Project Created? ID: {result['project_id']}")
        else:
            print("No Project ID returned. Data is ephemeral JSON.")
            print(">>> FLOW STOPS HERE: User must manually data entry result into DB. <<<")
            
    except Exception as e:
        print(f"Exception during request: {e}")

if __name__ == "__main__":
    test_flow()
