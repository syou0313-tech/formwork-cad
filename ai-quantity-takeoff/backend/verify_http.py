import urllib.request
import json
import sys

url = "http://localhost:8000/api/spatial/calculate/00000000-0000-0000-0000-000000000001"
print(f"Testing URL: {url}")
req = urllib.request.Request(url, method="POST")
try:
    with urllib.request.urlopen(req) as res:
        print(f"Status: {res.status}")
        data = json.load(res)
        summary = {
            "total_formwork_area_sqm": data.get("total_formwork_area_sqm"),
            "columns": len(data.get("results", {}).get("column", [])),
            "beams": len(data.get("results", {}).get("beam", [])),
            "walls": len(data.get("results", {}).get("wall", [])),
            "slabs": len(data.get("results", {}).get("slab", []))
        }
        print(json.dumps(summary, indent=2))
except Exception as e:
    print(f"Error: {e}")
    # Read error response body if available
    try:
        if hasattr(e, 'read'):
            print(e.read().decode())
    except:
        pass
    sys.exit(1)
