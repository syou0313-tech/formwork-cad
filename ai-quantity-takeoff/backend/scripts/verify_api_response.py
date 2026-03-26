"""APIレスポンス検証スクリプト"""
import requests
import json

PROJECT_ID = "00000000-0000-0000-0000-000000000001"
BASE_URL = "http://localhost:8085/api/spatial"

print("=" * 60)
print("API Response Verification")
print("=" * 60)

# Walls
walls_resp = requests.get(f"{BASE_URL}/walls/{PROJECT_ID}")
walls = walls_resp.json()
print(f"\nWalls: {len(walls)} total")
walls_with_openings = [w for w in walls if w.get('original_ai_data')]
print(f"  With openings (original_ai_data): {len(walls_with_openings)}")
for w in walls_with_openings[:3]:
    print(f"    {w['member_name']}: {w['original_ai_data']}")

# Slabs
slabs_resp = requests.get(f"{BASE_URL}/slabs/{PROJECT_ID}")
slabs = slabs_resp.json()
print(f"\nSlabs: {len(slabs)} total")
slabs_with_openings = [s for s in slabs if s.get('original_ai_data')]
print(f"  With openings (original_ai_data): {len(slabs_with_openings)}")
for s in slabs_with_openings[:3]:
    print(f"    {s['member_name']}: {s['original_ai_data']}")

# Stairs
stairs_resp = requests.get(f"{BASE_URL}/stairs/{PROJECT_ID}")
stairs = stairs_resp.json()
print(f"\nStairs: {len(stairs)} total")
for st in stairs[:2]:
    print(f"    {st.get('symbol')}/{st.get('member_name')}: grid={st.get('grid_x_from')}-{st.get('grid_y_from')}")

print("\n" + "=" * 60)
print("Summary: Data in API Response")
print("=" * 60)
print(f"Walls with openings: {len(walls_with_openings)}")
print(f"Slabs with openings: {len(slabs_with_openings)}")
print(f"Stairs: {len(stairs)}")
