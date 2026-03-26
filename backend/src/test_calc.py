import httpx
import json
import time

BASE_URL = "http://localhost:8000/api"

def run():
    print("Starting verification script...")
    
    # 1. Health Check
    try:
        with httpx.Client() as client:
            r = client.get("http://localhost:8000/health")
            print(f"Health: {r.status_code}")
            if r.status_code != 200:
                print(f"Server not healthy. Status: {r.status_code}")
                # return # Try to proceed anyway as health check might be different path
    except Exception as e:
        print(f"Connection failed: {e}")
        return

    client = httpx.Client(base_url=BASE_URL, timeout=30.0)

    try:
        # 2. Project
        print("Creating Project...")
        r = client.post("/projects", json={"name": "Calc Test", "description": "Verification"})
        if r.status_code != 200:
            print(f"Failed to create project: {r.text}")
            return
        project = r.json()
        project_id = project["id"]
        # project["floors"] is list.
        if not project["floors"]:
            print("No default floor created!")
            return
        floor_id = project["floors"][0]["id"]
        print(f"Project ID: {project_id}, Floor ID: {floor_id}")

        # 3. Members
        # C1 (Column) - 優先度高(10)
        c1 = {
            "type": "COL", "name": "C1",
            "width": 0.6, "depth": 0.6, "height": 3.0,
            "pos_x": 0, "pos_y": 0, "pos_z": 0 
        }
        
        # W1 (Wall) - 優先度低(30) - Intersects C1
        w1 = {
            "type": "WAL", "name": "W1",
            "width": 0.2, "depth": 3.0, "height": 3.0,
            "pos_x": 0, "pos_y": 0, "pos_z": 0
        }
        
        print("Creating Members...")
        r1 = client.post(f"/floors/{floor_id}/members", json=c1)
        r2 = client.post(f"/floors/{floor_id}/members", json=w1)
        
        if r1.status_code != 200 or r2.status_code != 200:
            print(f"Failed to create members: {r1.text}, {r2.text}")
            return

        # 4. Calculation
        print("Calculating...")
        time.sleep(2) # Wait for DB consistency
        r = client.get(f"/projects/{project_id}/calculation")
        if r.status_code != 200:
            print(f"Calculation failed: {r.text}")
            return
            
        result = r.json()
        print(json.dumps(result, indent=2))
        
        # 5. Assertions
        details = result["details"]
        c1_res = next((d for d in details if d["name"] == "C1"), None)
        w1_res = next((d for d in details if d["name"] == "W1"), None)
        
        if not c1_res or not w1_res:
            print("Members not found in result")
            return

        print(f"C1 Area: {c1_res['formwork_area']} (Expected: 7.2)")
        print(f"W1 Area: {w1_res['formwork_area']} (Expected: < 19.2 and > 0)")
        
        # 検証ロジック
        # C1は控除されないので 2.4 * 3.0 = 7.2
        # W1はC1(0.6x0.6)と重なる。W1は幅0.2。
        # W1の長さ3.0のうち、C1と重なるのは0.6。
        # 残りの長さ = 2.4。
        # 残りの形状は 長さ1.2の壁が2つ（間に0.6の隙間）。
        # それぞれの周長: (1.2*2 + 0.2*2) = 2.4 + 0.4 = 2.8m.
        # 合計周長: 2.8 * 2 = 5.6m.
        # 期待される型枠面積: 5.6 * 3.0 = 16.8 m2.
        
        expected_w1 = 16.8
        
        if abs(c1_res['formwork_area'] - 7.2) < 0.01 and abs(w1_res['formwork_area'] - expected_w1) < 0.1:
            print("VERIFICATION PASSED ✅")
        else:
            print(f"VERIFICATION FAILED ❌ (Expected W1: ~{expected_w1})")

    except Exception as e:
        print(f"Error: {e}")
    finally:
        client.close()

if __name__ == "__main__":
    run()
