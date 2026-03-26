
import requests
import sys

URL = "http://localhost:8000/api/projects/00000000-0000-0000-0000-000000000001/drawings"

try:
    response = requests.get(URL)
    if response.status_code == 200:
        print("Success (drawings):", response.json())
    else:
        print(f"Failed (drawings) with status {response.status_code}")
        print(response.text)

    # Try singular endpoint
    URL_SINGULAR = "http://localhost:8000/api/projects/00000000-0000-0000-0000-000000000001/drawing"
    response = requests.get(URL_SINGULAR)
    if response.status_code == 200:
        print("Success (drawing):", response.json())
    else:
        print(f"Failed (drawing) with status {response.status_code}")
        print(response.text)
except Exception as e:
    print(f"Exception: {e}")
