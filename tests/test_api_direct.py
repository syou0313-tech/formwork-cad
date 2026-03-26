import requests
import os

# Test the analyze-hybrid endpoint
pdf_path = r"C:\Users\syou\formwork_estimation_system\import_data\新栄1丁目　構造図.pdf"

# Check if sample PDF exists, if not create a minimal one
if not os.path.exists(pdf_path):
    print(f"Sample PDF not found at {pdf_path}")
    print("Please provide a PDF file to test with.")
    exit(1)

url = "http://localhost:8000/api/pdf-analysis/analyze-hybrid"

with open(pdf_path, 'rb') as f:
    files = {'file': ('test.pdf', f, 'application/pdf')}
    data = {
        'instruction': 'Identify all columns and walls',
        'page_number': 1,
        'project_knowledge': '{}'
    }
    
    print("=" * 80)
    print("Sending request to:", url)
    print("=" * 80)
    
    response = requests.post(url, files=files, data=data)
    
    print("=" * 80)
    print("Response Status:", response.status_code)
    print("Response Body:")
    print(response.json())
    print("=" * 80)
