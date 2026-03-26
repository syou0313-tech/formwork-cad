"""
簡易検証スクリプト - 基本的な動作確認
"""
import requests

BASE_URL = "http://localhost:8085/api/spatial"

print("=" * 60)
print("基本動作確認")
print("=" * 60)

# 1. 有効なUUIDでテスト
import uuid
valid_uuid = str(uuid.uuid4())

print(f"\n1. 有効なUUID: {valid_uuid}")
response = requests.get(f"{BASE_URL}/columns/{valid_uuid}")
print(f"   ステータス: {response.status_code}")
if response.status_code == 200:
    print("   ✅ 正常")
else:
    print(f"   ❌ エラー: {response.text}")

# 2. 無効なUUIDでテスト
print(f"\n2. 無効なUUID: invalid-uuid")
response = requests.get(f"{BASE_URL}/columns/invalid-uuid")
print(f"   ステータス: {response.status_code}")
if response.status_code == 400:
    print(f"   ✅ 正常（400エラー）")
    print(f"   メッセージ: {response.json().get('detail')}")
else:
    print(f"   ❌ 予期しないステータス: {response.text}")

# 3. bbox指定
print(f"\n3. bbox指定")
bbox = "139.0,35.0,139.5,35.5"
response = requests.get(f"{BASE_URL}/columns/{valid_uuid}", params={"bbox": bbox})
print(f"   ステータス: {response.status_code}")
if response.status_code == 200:
    print("   ✅ 正常")
else:
    print(f"   ❌ エラー: {response.text}")

# 4. 不正なbbox
print(f"\n4. 不正なbbox")
response = requests.get(f"{BASE_URL}/columns/{valid_uuid}", params={"bbox": "invalid"})
print(f"   ステータス: {response.status_code}")
if response.status_code == 400:
    print(f"   ✅ 正常（400エラー）")
    print(f"   メッセージ: {response.json().get('detail')}")
else:
    print(f"   ❌ 予期しないステータス")

print("\n" + "=" * 60)
print("基本動作確認完了")
print("=" * 60)
