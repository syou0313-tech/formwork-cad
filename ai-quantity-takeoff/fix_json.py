import json
import sys

# JSONファイルを読み込み
json_path = r"c:\Users\syou\formwork_estimation_system\ai-quantity-takeoff\backend\data\mock_detections\shinei_structure_elements.json"

# ファイルを文字列として読み込み、エスケープを修正
with open(json_path, 'r', encoding='utf-8') as f:
    content = f.read()

# エスケープされた\"page\"を"page"に修正
content = content.replace(r'\"page\"', '"page"')

# 修正した内容を書き戻す
with open(json_path, 'w', encoding='utf-8') as f:
    f.write(content)

print("✅ JSONファイルのエスケープを修正しました")

# 検証: JSONとして正しくパースできるか確認
try:
    with open(json_path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    print(f"✅ JSON検証成功: {data['total_elements']}個の要素")
    
    # 最初の要素のpageフィールドを確認
    if data['elements']:
        first_page = data['elements'][0].get('page')
        print(f"✅ 最初の要素のpage: {first_page}")
except Exception as e:
    print(f"❌ JSON検証失敗: {e}")
    sys.exit(1)
