"""
ビューポート・カリングのテスト
"""
import requests

# APIベースURL
BASE_URL = "http://localhost:8085/api/spatial"

def test_viewport_culling():
    """
    ビューポート・カリングの動作確認
    """
    print("=" * 60)
    print("ビューポート・カリングテスト")
    print("=" * 60)
    
    # テストプロジェクトID（既存のプロジェクトIDを使用）
    project_id = "test-project-id"
    
    # 1. bbox指定なし（全データ取得）
    print("\n1. bbox指定なし（全データ取得）")
    response = requests.get(f"{BASE_URL}/columns/{project_id}")
    if response.status_code == 200:
        all_columns = response.json()
        print(f"   ✅ 成功: {len(all_columns)}件の柱を取得")
    else:
        print(f"   ❌ エラー: {response.status_code}")
        print("   " + response.text)
    
    # 2. bbox指定あり（範囲を狭める）
    print("\n2. bbox指定あり（範囲を狭める）")
    bbox = "139.0,35.0,139.5,35.5"
    response = requests.get(f"{BASE_URL}/columns/{project_id}", params={"bbox": bbox})
    if response.status_code == 200:
        filtered_columns = response.json()
        print(f"   ✅ 成功: {len(filtered_columns)}件の柱を取得（フィルタ後）")
        if len(all_columns) > 0:
            reduction = (1 - len(filtered_columns) / len(all_columns)) * 100
            print(f"   📊 削減率: {reduction:.1f}%")
    else:
        print(f"   ❌ エラー: {response.status_code}")
        print(f"   {response.text}")
    
    # 3. 不正なbbox（エラーハンドリング確認）
    print("\n3. 不正なbbox（エラーハンドリング確認）")
    response = requests.get(f"{BASE_URL}/columns/{project_id}", params={"bbox": "invalid"})
    if response.status_code == 400:
        error_detail = response.json().get("detail", "")
        print(f"   ✅ 成功: 400エラーを正しく返却")
        print(f"   エラーメッセージ: {error_detail}")
    else:
        print(f"   ❌ 予期しないステータスコード: {response.status_code}")
    
    # 4. 他のエンドポイントも確認
    print("\n4. 他のエンドポイント（beams, walls, slabs）")
    for endpoint in ["beams", "walls", "slabs"]:
        response = requests.get(f"{BASE_URL}/{endpoint}/{project_id}", params={"bbox": bbox})
        if response.status_code == 200:
            data = response.json()
            print(f"   ✅ {endpoint}: {len(data)}件")
        else:
            print(f"   ❌ {endpoint}: エラー {response.status_code}")
    
    print("\n" + "=" * 60)
    print("テスト完了")
    print("=" * 60)

if __name__ == "__main__":
    test_viewport_culling()
