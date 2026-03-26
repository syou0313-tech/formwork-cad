"""
PDF解析結果をデータベースに保存するスクリプト
実際に使えるプロジェクトデータを作成
"""
import json
import requests

# PDF解析結果を読み込み
with open('pdf_analysis_result.json', 'r', encoding='utf-8') as f:
    data = json.load(f)

project_info = data['project_info']
estimation_items = data['estimation_items']

print("=" * 60)
print("PDF解析結果をデータベースに保存")
print("=" * 60)

# 1. プロジェクトを作成
print("\n[1/3] プロジェクトを作成中...")
project_data = {
    "name": project_info['name'],
    "client_name": project_info.get('client_name', ''),
    "location": project_info.get('location', ''),
    "description": "AI図面解析により自動作成"
}

response = requests.post('http://localhost:8000/api/projects', json=project_data)
if response.status_code in [200, 201]:
    project = response.json()
    project_id = project['id']
    print(f"✓ プロジェクト作成成功: ID={project_id}, 名称={project['name']}")
else:
    print(f"✗ プロジェクト作成失敗: {response.status_code}")
    print(response.text)
    exit(1)

# 2. 積算区分を作成
print("\n[2/3] 積算区分を作成中...")
estimation_data = {
    "name": "AI解析結果",
    "status": "draft"
}

response = requests.post(f'http://localhost:8000/api/projects/{project_id}/estimations', json=estimation_data)
if response.status_code in [200, 201]:
    estimation = response.json()
    estimation_id = estimation['id']
    print(f"✓ 積算区分作成成功: ID={estimation_id}")
else:
    print(f"✗ 積算区分作成失敗: {response.status_code}")
    print(response.text)
    exit(1)

# 3. 明細を追加
print(f"\n[3/3] 明細を追加中... (合計{len(estimation_items)}件)")
success_count = 0
failed_count = 0

for idx, item in enumerate(estimation_items, 1):
    item_data = {
        "item_type": item['item_type'],
        "name": item['name'],
        "quantity": float(item['quantity']),
        "unit": item['unit'],
        "unit_price": float(item['unit_price']),
        "amount": float(item['amount']),
        "remarks": item.get('remarks', '')
    }
    
    response = requests.post(f'http://localhost:8000/api/estimations/{estimation_id}/items', json=item_data)
    if response.status_code in [200, 201]:
        success_count += 1
        print(f"  [{idx}/{len(estimation_items)}] ✓ {item['name']}")
    else:
        failed_count += 1
        print(f"  [{idx}/{len(estimation_items)}] ✗ {item['name']} - エラー: {response.status_code}")

print("\n" + "=" * 60)
print("保存完了")
print("=" * 60)
print(f"プロジェクトID: {project_id}")
print(f"積算区分ID: {estimation_id}")
print(f"明細: 成功={success_count}, 失敗={failed_count}")
print("\nブラウザで http://localhost:8000 にアクセスして確認してください。")
print("=" * 60)
