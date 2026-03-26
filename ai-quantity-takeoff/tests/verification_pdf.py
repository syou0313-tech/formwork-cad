import requests
import sys

BASE_URL = "http://localhost:8085/api/export" # Use correct port

def test_pdf_export():
    print(">>> Testing PDF Export...")
    
    # Use default project ID or one that exists
    project_id = "00000000-0000-0000-0000-000000000001" 
    
    url = f"{BASE_URL}/quotations/{project_id}/pdf"
    print(f"Fetching PDF from: {url}")
    
    try:
        res = requests.get(url, stream=True)
        if res.status_code == 200:
            content_type = res.headers.get('Content-Type')
            print(f"Content-Type: {content_type}")
            
            if 'application/pdf' in content_type:
                # Check file signature
                header = res.raw.read(4)
                print(f"File Header: {header}")
                if header.startswith(b'%PDF'):
                   print("SUCCESS: Valid PDF received.")
                   
                   # Save for manual inspection
                   with open("test_quotation.pdf", "wb") as f:
                       f.write(b'%PDF') # Write header back
                       f.write(res.raw.read())
                else:
                   print("FAIL: Invalid PDF header.")
                   sys.exit(1)
            else:
                 print(f"FAIL: Unexpected Content-Type: {content_type}")
                 sys.exit(1)
        else:
            print(f"FAIL: Status Code {res.status_code}")
            print(res.text)
            sys.exit(1)
            
    except Exception as e:
        print(f"FAIL: Exception {e}")
        sys.exit(1)

if __name__ == "__main__":
    test_pdf_export()
