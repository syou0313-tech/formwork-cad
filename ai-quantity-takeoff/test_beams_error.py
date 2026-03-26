"""
beamsエンドポイントのエラーを詳細に調査
"""
import requests
import json

BASE_URL = "http://localhost:8085/api/spatial"
project_id = "test-project-id"

print("=" * 60)
print("beamsエンドポイント詳細調査")
print("=" * 60)

# 1. bbox指定なし
print("\n1. bbox指定なし")
try:
    response = requests.get(f"{BASE_URL}/beams/{project_id}")
    print(f"   ステータスコード: {response.status_code}")
    if response.status_code == 200:
        data = response.json()
        print(f"   ✅ 成功: {len(data)}件")
    else:
        print(f"   ❌ エラー:")
        print(f"   {response.text}")
except Exception as e:
    print(f"   ❌ 例外: {str(e)}")

# 2. bbox指定あり
print("\n2. bbox指定あり")
bbox = "139.0,35.0,139.5,35.5"
try:
    response = requests.get(f"{BASE_URL}/beams/{project_id}", params={"bbox": bbox})
    print(f"   ステータスコード: {response.status_code}")
    if response.status_code == 200:
        data = response.json()
        print(f"   ✅ 成功: {len(data)}件")
    else:
        print(f"   ❌ エラー:")
        print(f"   {response.text}")
except Exception as e:
    print(f"   ❌ 例外: {str(e)}")

# 3. 比較: columnsエンドポイント
print("\n3. 比較: columnsエンドポイント")
try:
    response = requests.get(f"{BASE_URL}/columns/{project_id}")
    print(f"   ステータスコード: {response.status_code}")
    if response.status_code == 200:
        data = response.json()
        print(f"   ✅ 成功: {len(data)}件")
except Exception as e:
    print(f"   ❌ 例外: {str(e)}")

print("\n" + "=" * 60)
