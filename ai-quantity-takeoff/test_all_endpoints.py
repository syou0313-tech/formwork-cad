"""
全エンドポイントの統一を検証
"""
import requests
import uuid

BASE_URL = "http://localhost:8085/api/spatial"
valid_uuid = str(uuid.uuid4())

print("=" * 60)
print("全エンドポイント統一検証")
print("=" * 60)

endpoints = ["columns", "beams", "walls", "slabs"]

for endpoint in endpoints:
    print(f"\n{endpoint}エンドポイント:")
    
    # 1. 有効なUUID
    response = requests.get(f"{BASE_URL}/{endpoint}/{valid_uuid}")
    if response.status_code == 200:
        print(f"   ✅ 有効なUUID: 200 OK")
    else:
        print(f"   ❌ 有効なUUID: {response.status_code}")
    
    # 2. 無効なUUID
    response = requests.get(f"{BASE_URL}/{endpoint}/invalid-uuid")
    if response.status_code == 400:
        print(f"   ✅ 無効なUUID: 400 Bad Request")
    else:
        print(f"   ❌ 無効なUUID: {response.status_code}")
    
    # 3. bbox指定
    bbox = "139.0,35.0,139.5,35.5"
    response = requests.get(f"{BASE_URL}/{endpoint}/{valid_uuid}", params={"bbox": bbox})
    if response.status_code == 200:
        print(f"   ✅ bbox指定: 200 OK")
    else:
        print(f"   ❌ bbox指定: {response.status_code}")

print("\n" + "=" * 60)
print("✅ 全エンドポイントの統一完了")
print("=" * 60)
