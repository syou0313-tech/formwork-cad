import requests
import sys

try:
    print("Testing connectivity to http://localhost:8085/api/docs ...", flush=True)
    resp = requests.get("http://localhost:8085/api/docs", timeout=5)
    print(f"Status Code: {resp.status_code}", flush=True)
    if resp.status_code == 200:
        print("✅ Connectivity OK", flush=True)
    else:
        print("❌ Connectivity Failed", flush=True)
except Exception as e:
    print(f"❌ Exception: {e}", flush=True)
