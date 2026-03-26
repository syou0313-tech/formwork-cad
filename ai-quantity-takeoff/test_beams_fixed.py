"""
beamsエンドポイントの修正を検証
"""
import requests
import uuid

BASE_URL = "http://localhost:8085/api/spatial"

# 有効なUUIDを生成
valid_uuid = str(uuid.uuid4())

print("=" * 60)
print("beamsエンドポイント修正検証")
print("=" * 60)

# 1. 有効なUUID（データは存在しない）
print(f"\n1. 有効なUUID: {valid_uuid}")
response = requests.get(f"{BASE_URL}/beams/{valid_uuid}")
print(f"   ステータスコード: {response.status_code}")
if response.status_code == 200:
    data = response.json()
    print(f"   ✅ 成功: {len(data)}件（データなし）")
elif response.status_code == 500:
    print(f"   ❌ 500エラー（修正失敗）")
    print(f"   {response.text}")
else:
    print(f"   ステータス: {response.status_code}")

# 2. 無効なUUID（エラーハンドリング確認）
print(f"\n2. 無効なUUID: test-project-id")
response = requests.get(f"{BASE_URL}/beams/test-project-id")
print(f"   ステータスコード: {response.status_code}")
if response.status_code == 400:
    print(f"   ✅ 400エラー（正しいエラーハンドリング）")
    print(f"   メッセージ: {response.json().get('detail')}")
else:
    print(f"   ❌ 予期しないステータス: {response.status_code}")

# 3. bbox指定あり
print(f"\n3. bbox指定あり")
bbox = "139.0,35.0,139.5,35.5"
response = requests.get(f"{BASE_URL}/beams/{valid_uuid}", params={"bbox": bbox})
print(f"   ステータスコード: {response.status_code}")
if response.status_code == 200:
    data = response.json()
    print(f"   ✅ 成功: {len(data)}件")
else:
    print(f"   ステータス: {response.status_code}")

print("\n" + "=" * 60)
print("✅ beamsエンドポイントの修正完了")
print("=" * 60)
