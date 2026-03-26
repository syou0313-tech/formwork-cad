
import requests

def verify_seed():
    base_url = "http://localhost:8000/api"
    
    # 1. Check count before
    try:
        r = requests.get(f"{base_url}/materials")
        before_count = len(r.json())
        print(f"Materials before: {before_count}")
    except Exception as e:
        print(f"Error connecting: {e}")
        return

    # 2. Trigger Seed
    print("Triggering seed...")
    r = requests.post(f"{base_url}/materials/seed")
    if r.status_code == 201:
        print("Seed success!")
    else:
        print(f"Seed failed: {r.status_code} {r.text}")
        
    # 3. Check count after
    r = requests.get(f"{base_url}/materials")
    after_count = len(r.json())
    print(f"Materials after: {after_count}")
    
    # Check specific items
    items = r.json()
    targets = ["塗装パネル 600x1800", "フォームタイ (標準)", "単管パイプ 4m"]
    found = 0
    for t in targets:
        if any(i['name'] == t for i in items):
            print(f"Found: {t}")
            found += 1
        else:
            print(f"Missing: {t}")
            
    if found == len(targets):
        print("All target items found. Verification PASSED.")

if __name__ == "__main__":
    verify_seed()
